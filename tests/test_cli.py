import json
import os
import sys
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent


def cli(*args):
    return subprocess.run(['uv', 'run', 'cron-twinread', *args], cwd=ROOT, capture_output=True, text=True, timeout=35)


def test_sample_output():
    result = cli('0 0 1 * MON', '--from', '2026-12-01T00:00:00Z')
    assert result.returncode == 1
    assert result.stdout.splitlines()[0] == 'cron-twinread 0.1.0  from Tue 2026-12-01 00:00 UTC  5 runs each'
    assert '\n'.join(result.stdout.splitlines()[1:]) == '''read by: croniter 7.0.0, apscheduler 3.11.3, celery 5.7.0, cron-parser 5.10.7, croner 11.1.0, cron 4.4.2
skipped: none

DIFF  0 0 1 * MON  2 different readings
  A  croniter, cron-parser, croner, cron
     Mon 2026-12-07 00:00, Mon 2026-12-14 00:00, Mon 2026-12-21 00:00, ...
  B  apscheduler, celery  -- skips runs A has
     Mon 2027-02-01 00:00, Mon 2027-03-01 00:00, Mon 2027-11-01 00:00, ...
     first differs at run 1: A has Mon 2026-12-07 00:00, this has Mon 2027-02-01 00:00
  note: day-of-month and day-of-week are both restricted: classic cron runs when either matches, some libraries need both

1 of 1 expressions read differently.'''


def test_exit_codes_and_inputs():
    assert cli('0 9 * * MON-FRI', '--from', '2026-12-01T00:00:00Z').returncode == 0
    assert cli('0 0 1 * MON', '--libs', 'croniter', '--from', '2026-12-01T00:00:00Z').returncode == 2
    for args in [(), ('* * * * *', '--count', '0'), ('* * * * *', '--tz', 'No/Such_Zone'), ('* * * * *', '--libs', 'wrong'), ('* * * * *', '--from', 'bad'), ('--bad-option',)]:
        assert cli(*args).returncode == 3


def test_json_and_naive_from():
    result = cli('0 0 1 * MON', '--from', '2026-12-01T00:00:00', '--tz', 'America/New_York', '--json')
    assert result.returncode == 1
    data = json.loads(result.stdout)
    assert data['from'] == '2026-12-01T00:00:00-05:00'
    assert data['summary'] == {'expressions': 1, 'differ': 1}
    assert len(data['libraries']) == 6
    assert data['expressions'][0]['groups'][0]['runs'][0].endswith('-05:00')


def test_dst_header_names_zone():
    result = cli('30 2 * * *', '--tz', 'America/New_York', '--from', '2027-03-13T00:00:00-05:00')
    assert result.returncode == 1
    lines = result.stdout.splitlines()
    assert lines[0] == 'cron-twinread 0.1.0  from Sat 2027-03-13 00:00-05:00 America/New_York  5 runs each'
    assert '  B  apscheduler, celery, cron-parser  -- differs around a DST change' in lines


def test_install_js_failure_keeps_stdout_clean():
    env = {**os.environ, 'PATH': str(Path(sys.executable).parent)}
    result = subprocess.run([sys.executable, '-m', 'cron_twinread.cli', '--install-js', '--json', '* * * * *'],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=35)
    assert result.returncode == 3
    assert result.stdout == ''
    assert 'npm install --prefix' in result.stderr and 'npm not found' in result.stderr


def test_default_from_is_whole_minute():
    data = json.loads(cli('* * * * *', '--libs', 'croniter,apscheduler', '--json').stdout)
    start = datetime.fromisoformat(data['from'])
    assert (start.second, start.microsecond) == (0, 0)
