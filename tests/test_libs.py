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


def test_cron_search_horizon_follows_start_not_today():
    # npm cron stops looking 8 years after today. Starts past that must not read as rejections.
    start = datetime.fromisoformat('2095-12-31T00:00:00+00:00')
    expected = {
        # April, June, September and November have no 31st.
        '0 0 31 3-6 *': ['2096-03-31', '2096-05-31', '2097-03-31', '2097-05-31', '2098-03-31'],
        # Either day field matches: 2096-01-31 is a Tuesday, the rest are Mondays.
        '0 0 31 * 1': ['2096-01-02', '2096-01-09', '2096-01-16', '2096-01-23', '2096-01-30', '2096-01-31'],
        '0 0 * * 0': ['2096-01-01', '2096-01-08', '2096-01-15', '2096-01-22', '2096-01-29'],
        '0 0 * * 7': ['2096-01-01', '2096-01-08', '2096-01-15', '2096-01-22', '2096-01-29'],
        # 2100 is not a leap year, so no run is within the five-year search after the first.
        '0 0 29 2 *': ['2096-02-29'],
    }
    # Reversed order: the clock moved for cron must not leak into the libraries read after it.
    readings = run_libraries(list(expected), start, 'UTC', 6, ['cron', 'croner', 'cron-parser', 'croniter'],
                             Path(__file__).parent)
    skip_if_node_libraries_missing(readings)
    for name, entry in readings.items():
        for (expr, days), result in zip(expected.items(), entry['results']):
            assert result['status'] == 'ok', (name, expr, result)
            assert [run.date().isoformat() for run in result['runs']][:len(days)] == days, (name, expr)


def test_cron_accepts_leap_day_eight_years_away_but_still_rejects_impossible_date():
    # The next February 29 after 2096 is in 2104: accepted, but outside the five-year search.
    start = datetime.fromisoformat('2096-02-29T23:30:00+09:00')
    entry = run_libraries(['0 23 29 2 *', '0 0 31 2 *'], start, 'Asia/Tokyo', 5, ['cron'],
                          Path(__file__).parent)['cron']
    if entry['status'] == 'skipped':
        skip_or_fail(entry['reason'])
    leap_day, impossible = entry['results']
    assert leap_day == {'status': 'ok', 'runs': []}
    assert impossible['status'] == 'rejects'


@pytest.mark.parametrize('expr, start, expected', [
    # Lord Howe turns back 30 minutes on Sunday 2027-04-04; cron-parser gets stuck looking for that day's run.
    ('0 6 * * 0-7', '2027-04-01T00:00:00+11:00', ['2027-04-01', '2027-04-02', '2027-04-03']),
    ('0 6 * * 7', '2027-03-20T00:00:00+11:00', ['2027-03-21', '2027-03-28']),
])
def test_cron_parser_keeps_runs_found_before_it_gets_stuck(expr, start, expected):
    start = datetime.fromisoformat(start)
    # The zero step is rejected before any run, and must stay a rejection.
    entry = run_libraries([expr, '*/0 * * * *'], start, 'Australia/Lord_Howe', 5, ['cron-parser'],
                          Path(__file__).parent)['cron-parser']
    if entry['status'] == 'skipped':
        skip_or_fail(entry['reason'])
    found, zero_step = entry['results']
    assert found['status'] == 'ok', found
    assert [run.astimezone(start.tzinfo).isoformat() for run in found['runs']] == [
        f'{day}T06:00:00+11:00' for day in expected]
    assert zero_step['status'] == 'rejects'


def skip_if_node_libraries_missing(readings):
    for library in LIBRARIES[3:]:
        if readings[library]['status'] == 'skipped':
            skip_or_fail(f"{library}: {readings[library]['reason']}")


@pytest.mark.parametrize('expr, start, expected', [
    ('* * * * * *', '1969-12-31T23:59:57.999500+00:00', ['1969-12-31T23:59:58+00:00', '1969-12-31T23:59:59+00:00']),
    ('* * * * *', '1969-12-31T23:57:59.999500+00:00', ['1969-12-31T23:58:00+00:00', '1969-12-31T23:59:00+00:00']),
], ids=['six_fields', 'five_fields'])
def test_fractional_start_before_1970_keeps_the_next_run(expr, start, expected):
    # The start is sent to Node in whole milliseconds. Rounding it up moved it onto the next run, which was then skipped.
    results = run_libraries([expr], datetime.fromisoformat(start), 'UTC', 2,
                            ['croniter', 'cron-parser', 'croner', 'cron'], Path(__file__).parent)
    for name, entry in results.items():
        if entry['status'] == 'skipped':
            skip_or_fail(f"{name}: {entry['reason']}")
        assert [run.isoformat() for run in entry['results'][0]['runs']] == expected, name
