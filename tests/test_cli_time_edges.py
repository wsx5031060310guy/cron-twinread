import json
import os
import subprocess
import sys
from pathlib import Path

from cron_twinread.cli import _time


ROOT = Path(__file__).resolve().parents[1]


def cli(*args):
    env = {**os.environ, 'PYTHONPATH': str(ROOT / 'src')}
    return subprocess.run([sys.executable, '-m', 'cron_twinread.cli', '0 0 * * *', *args],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=35)


def test_time_preserves_historical_offset_seconds_and_existing_formats():
    assert _time('1850-01-01T00:00:00+09:18:59', 'Asia/Tokyo').endswith('+09:18:59')
    assert _time('1850-01-01T00:00:00-04:56:02', 'America/New_York').endswith('-04:56:02')
    assert _time('2026-12-01T09:00:00+09:00', 'Asia/Tokyo').endswith('+09:00')
    assert _time('2026-12-01T00:00:00+00:00', 'UTC') == 'Tue 2026-12-01 00:00'


def test_cli_header_shows_historical_offset_seconds():
    result = cli('--tz', 'Asia/Tokyo', '--from', '1850-01-01T00:00',
                 '--count', '1', '--libs', 'croniter')
    assert result.returncode == 2, result.stderr
    assert '+09:18:59 Asia/Tokyo' in result.stdout.splitlines()[0]


def test_naive_from_rejects_dst_gap():
    result = cli('--tz', 'America/New_York', '--from', '2026-03-08T02:30',
                 '--libs', 'croniter,apscheduler')
    assert result.returncode == 3
    assert result.stdout == ''
    assert 'nonexistent' in result.stderr
    assert '--from' in result.stderr and 'America/New_York' in result.stderr


def test_explicit_offset_from_in_dst_gap_is_accepted():
    result = cli('--tz', 'America/New_York', '--from', '2026-03-08T02:30-05:00',
                 '--libs', 'croniter,apscheduler', '--json')
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['from'] == '2026-03-08T03:30:00-04:00'


def test_naive_from_in_dst_fold_uses_first_occurrence():
    result = cli('--tz', 'America/New_York', '--from', '2026-11-01T01:30',
                 '--libs', 'croniter,apscheduler', '--json')
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['from'] == '2026-11-01T01:30:00-04:00'


def test_naive_from_in_utc_is_accepted():
    result = cli('--tz', 'UTC', '--from', '2026-03-08T02:30',
                 '--libs', 'croniter,apscheduler', '--json')
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['from'] == '2026-03-08T02:30:00+00:00'
