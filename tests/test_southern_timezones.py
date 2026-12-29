"""Fixed-instant readings around southern DST and fractional UTC offsets."""

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from cron_twinread.libs import LIBRARIES, run_libraries


TESTS = Path(__file__).parent
UTC = timezone.utc


@pytest.mark.parametrize(('zone', 'start', 'expr', 'common', 'different'), [
    ('Australia/Sydney', '2027-10-02T00:00:00+10:00', '30 2 * * *',
     ['2027-10-01T16:30:00Z', '2027-10-02T16:30:00Z', '2027-10-03T15:30:00Z'],
     {'croniter': {1: '2027-10-02T16:00:00Z'},
      'croner': {1: '2027-10-02T16:00:00Z'}, 'cron': {1: '2027-10-02T16:00:00Z'}}),
    ('Australia/Sydney', '2027-04-03T00:00:00+11:00', '30 2 * * *',
     ['2027-04-02T15:30:00Z', '2027-04-03T15:30:00Z', '2027-04-04T16:30:00Z'],
     {'croniter': {2: '2027-04-03T16:30:00Z'},
      'apscheduler': {2: '2027-04-03T16:30:00Z'}}),
    ('Australia/Lord_Howe', '2027-10-02T00:00:00+10:30', '15 2 * * *',
     ['2027-10-01T15:45:00Z', '2027-10-02T15:45:00Z', '2027-10-03T15:15:00Z'],
     {'croniter': {1: '2027-10-02T15:30:00Z'},
      'croner': {1: '2027-10-02T15:30:00Z'}, 'cron': {1: '2027-10-02T15:30:00Z'},
      'cron-parser': {1: '2027-10-03T15:15:00Z', 2: '2027-10-04T15:15:00Z'}}),
    ('Australia/Lord_Howe', '2027-04-03T00:00:00+11:00', '45 1 * * *',
     ['2027-04-02T14:45:00Z', '2027-04-03T14:45:00Z', '2027-04-04T15:15:00Z'],
     {'croniter': {2: '2027-04-03T15:15:00Z'},
      'apscheduler': {2: '2027-04-03T15:15:00Z'}}),
    ('Asia/Kolkata', '2026-12-31T00:00:00Z', '0 9 * * *',
     ['2026-12-31T03:30:00Z', '2027-01-01T03:30:00Z', '2027-01-02T03:30:00Z'], {}),
    ('Asia/Kathmandu', '2026-12-31T00:00:00Z', '0 9 * * *',
     ['2026-12-31T03:15:00Z', '2027-01-01T03:15:00Z', '2027-01-02T03:15:00Z'], {}),
    ('Australia/Sydney', '2026-12-31T12:00:00Z', '0 0 * * *',
     ['2026-12-31T13:00:00Z', '2027-01-01T13:00:00Z', '2027-01-02T13:00:00Z'], {}),
], ids=['sydney-october-gap', 'sydney-april-fold', 'lord-howe-october-gap',
        'lord-howe-april-fold', 'kolkata-new-year', 'kathmandu-new-year',
        'sydney-local-new-year'])
def test_library_instants_across_dst_and_new_year(monkeypatch, zone, start, expr, common, different):
    # A deliberately unrelated host zone must not change any library's UTC reading.
    monkeypatch.setenv('TZ', 'Pacific/Honolulu')
    start_at = datetime.fromisoformat(start.replace('Z', '+00:00'))
    readings = run_libraries([expr], start_at, zone, 3, LIBRARIES, TESTS)
    expected = [datetime.fromisoformat(value.replace('Z', '+00:00')) for value in common]
    for name in LIBRARIES:
        assert readings[name]['status'] == 'ok', (name, readings[name].get('reason'))
        row = readings[name]['results'][0]
        assert row['status'] == 'ok', (name, row)
        wanted = expected.copy()
        for index, value in different.get(name, {}).items():
            wanted[index] = datetime.fromisoformat(value.replace('Z', '+00:00'))
        assert row['runs'] == wanted, name
        assert all(run.tzinfo == UTC and run > start_at.astimezone(UTC) for run in row['runs'])


@pytest.mark.parametrize(('zone', 'gap', 'fold', 'first_offset'), [
    ('Australia/Sydney', '2027-10-03T02:30', '2027-04-04T02:30', '+11:00'),
    ('Australia/Lord_Howe', '2027-10-03T02:15', '2027-04-04T01:45', '+11:00'),
], ids=['sydney', 'lord-howe'])
def test_cli_naive_start_gap_and_fold(monkeypatch, zone, gap, fold, first_offset):
    monkeypatch.setenv('TZ', 'Pacific/Honolulu')
    for value, exit_code in [(gap, 3), (fold, 0)]:
        result = subprocess.run(
            [sys.executable, '-m', 'cron_twinread.cli', '0 9 * * *', '--tz', zone,
             '--from', value, '--libs', 'croniter,apscheduler', '--count', '1', '--json'],
            cwd=TESTS, env=os.environ.copy(), capture_output=True, text=True, timeout=35,
        )
        assert result.returncode == exit_code, result.stderr
        if value == gap:
            assert 'nonexistent local time' in result.stderr
        else:
            assert json.loads(result.stdout)['from'] == f'{fold}:00{first_offset}'


@pytest.mark.parametrize(('zone', 'start', 'expected_local'), [
    ('Asia/Kolkata', '2026-12-31T23:45:00Z', '2027-01-01T09:00:00+05:30'),
    ('Asia/Kathmandu', '2026-12-31T23:45:00Z', '2027-01-01T09:00:00+05:45'),
    ('Australia/Sydney', '2026-12-31T12:00:00Z', '2027-01-01T00:00:00+11:00'),
], ids=['kolkata', 'kathmandu', 'sydney'])
def test_cli_json_preserves_local_offset_across_utc_year(monkeypatch, zone, start, expected_local):
    monkeypatch.setenv('TZ', 'Pacific/Honolulu')
    hour = '0' if zone == 'Australia/Sydney' else '9'
    result = subprocess.run(
        [sys.executable, '-m', 'cron_twinread.cli', f'0 {hour} * * *', '--tz', zone,
         '--from', start, '--libs', 'croniter,apscheduler', '--count', '1', '--json'],
        cwd=TESTS, env=os.environ.copy(), capture_output=True, text=True, timeout=35,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report['tz'] == zone
    assert report['summary']['differ'] == 0
    assert report['expressions'][0]['groups'][0]['runs'] == [expected_local]
    assert datetime.fromisoformat(expected_local).astimezone(UTC) > datetime.fromisoformat(start.replace('Z', '+00:00'))
    assert datetime.fromisoformat(expected_local).astimezone(ZoneInfo(zone)).isoformat() == expected_local
