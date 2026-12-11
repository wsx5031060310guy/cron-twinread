import json
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest

from cron_twinread.libs import run_libraries, LIBRARIES
from conftest import skip_or_fail

DATA = json.loads((Path(__file__).parent / 'expected.json').read_text())

@pytest.mark.parametrize('case', DATA['cases'], ids=lambda c: c['id'])
@pytest.mark.parametrize('library', LIBRARIES)
def test_expected_reading(case, library):
    start = datetime.fromisoformat(case.get('from', DATA['default_from']).replace('Z', '+00:00'))
    result = run_libraries([case['expr']], start, case.get('tz', 'UTC'), 5, [library], Path(__file__).parent)[library]
    if result['status'] == 'skipped':
        # CI installs every library, so a skip there means the adapter broke.
        skip_or_fail(result['reason'])
    reading = result['results'][0]
    expected = case['expect'][library]
    if 'rejects' in expected:
        assert reading['status'] == 'rejects'
    else:
        assert reading['status'] == 'ok'
        assert [v.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z') for v in reading['runs']] == expected['runs']

@pytest.mark.parametrize('case_id', ['dst_gap', 'dst_fold', 'first_monday'])
def test_celery_matches_minute_by_minute_is_due(case_id):
    from celery import Celery
    from celery.schedules import crontab
    from zoneinfo import ZoneInfo
    case = next(c for c in DATA['cases'] if c['id'] == case_id)
    start = datetime.fromisoformat(case.get('from', DATA['default_from']).replace('Z', '+00:00'))
    zone = ZoneInfo(case.get('tz', 'UTC'))
    fields = case['expr'].split()
    app = Celery(set_as_current=False)
    app.conf.timezone = zone.key
    app.conf.enable_utc = True
    clock = [start]
    schedule = crontab(minute=fields[0], hour=fields[1], day_of_month=fields[2], month_of_year=fields[3], day_of_week=fields[4], app=app, nowfun=lambda: clock[0].astimezone(zone))
    reference = []
    last = start
    cursor = start.astimezone(timezone.utc).replace(second=0, microsecond=0)
    while len(reference) < 5 and cursor < start.astimezone(timezone.utc) + timedelta(days=5*366):
        cursor += timedelta(minutes=1)
        if cursor <= last.astimezone(timezone.utc):
            continue
        clock[0] = cursor
        if schedule.is_due(last.astimezone(zone))[0]:
            reference.append(cursor)
            last = cursor
    actual = run_libraries([case['expr']], start, zone.key, 5, ['celery'])['celery']['results'][0]['runs']
    assert actual == reference


def test_leap_day_search_horizon_matches_across_runtimes():
    start = datetime.fromisoformat('2024-02-29T00:00:00+00:00')
    readings = run_libraries(['0 0 1 3 *'], start, 'UTC', 20, search_path=Path(__file__).parent)
    expected = [datetime(year, 3, 1, tzinfo=timezone.utc) for year in range(2024, 2029)]
    for library in LIBRARIES[:3]:
        assert readings[library]['status'] == 'ok'
        assert readings[library]['results'][0]['runs'] == expected
    skip_if_node_libraries_missing(readings)
    for library in LIBRARIES[3:]:
        assert readings[library]['status'] == 'ok'
        assert readings[library]['results'][0]['runs'] == expected


def test_celery_respects_cutoff_between_whole_minutes():
    # Cutoff is 2031-12-01T00:00:30Z; the 00:01 run that day is past it for every library.
    start = datetime.fromisoformat('2026-12-01T00:00:30+00:00')
    readings = run_libraries(['1 0 1 12 *'], start, 'UTC', 20, search_path=Path(__file__).parent)
    runs = {name: readings[name]['results'][0]['runs'] for name in LIBRARIES[:3]}
    assert runs['celery'][-1] == datetime(2030, 12, 1, 0, 1, tzinfo=timezone.utc)
    assert all(value == runs['croniter'] for value in runs.values())
    skip_if_node_libraries_missing(readings)
    runs.update({name: readings[name]['results'][0]['runs'] for name in LIBRARIES[3:]})
    assert all(value == runs['croniter'] for value in runs.values())


def skip_if_node_libraries_missing(readings):
    for library in LIBRARIES[3:]:
        if readings[library]['status'] == 'skipped':
            skip_or_fail(f"{library}: {readings[library]['reason']}")
