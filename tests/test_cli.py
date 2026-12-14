import json
import os
import sys
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from conftest import skip_or_fail

ROOT = Path(__file__).parent


def cli(*args):
    return subprocess.run([sys.executable, '-m', 'cron_twinread.cli', *args], cwd=ROOT,
                          capture_output=True, text=True, timeout=35)


def skip_if_node_libraries_missing(result, *args):
    if 'skipped: none' in result.stdout.splitlines():
        return
    report = json.loads(cli(*args, '--json').stdout)
    for library in report['libraries']:
        if library['name'] in ('cron-parser', 'croner', 'cron') and library['status'] == 'skipped':
            skip_or_fail(f"{library['name']}: {library['reason']}")


def test_sample_output():
    args = ('0 0 1 * MON', '--from', '2026-12-01T00:00:00Z')
    result = cli(*args)
    assert result.returncode == 1
    assert result.stdout.splitlines()[0] == 'cron-twinread 0.3.0  from Tue 2026-12-01 00:00 UTC  5 runs each'
    skip_if_node_libraries_missing(result, *args)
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


def test_cli_uses_active_python_without_uv_on_path(monkeypatch):
    monkeypatch.setenv('PATH', str(Path(sys.executable).parent))
    result = cli('0 9 * * *', '--libs', 'croniter,apscheduler',
                 '--from', '2026-12-01T00:00:00Z', '--json')
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report['summary'] == {'expressions': 1, 'differ': 0, 'exit_code': 0}
    assert report['expressions'][0]['groups'][0]['runs'][0] == '2026-12-01T09:00:00+00:00'


def test_help_explains_required_expression_and_options():
    result = cli('--help')
    assert result.returncode == 0
    assert 'usage: cron-twinread [EXPR ...] [--file PATH]' in result.stdout
    assert 'cron-twinread --install-js' in result.stdout
    for text in ('--file PATH', 'one expression per nonblank line', 'stdin', '--version',
                 '--from ISO8601', '--tz NAME', '--count N', '--libs LIST',
                 '1 to 20', 'Default: 5',
                 'Machine-readable', 'Node libraries', 'at least one'):
        assert text in result.stdout
    for name in ('croniter', 'apscheduler', 'celery', 'cron-parser', 'croner', 'cron'):
        assert name in result.stdout
    assert 'croniter,apscheduler,celery,cron-parser,croner,cron' in result.stdout


def test_one_library_is_reported_as_inconclusive():
    result = cli('*/5 * * * *', '--libs', 'croniter', '--from', '2026-12-01T00:00:00Z')
    assert result.returncode == 2
    assert 'INCONCLUSIVE  */5 * * * *' in result.stdout
    assert 'SAME  */5 * * * *' not in result.stdout
    assert 'Fewer than two libraries available; comparison inconclusive.' in result.stdout


def test_parent_project_cron_parser_4_is_skipped_instead_of_false_diff(tmp_path):
    package = tmp_path / 'node_modules' / 'cron-parser'
    package.mkdir(parents=True)
    (package / 'package.json').write_text('{"name":"cron-parser","version":"4.9.0","main":"index.js"}')
    (package / 'index.js').write_text('module.exports = {parseExpression() { throw new Error("unexpected call"); }};')
    child = tmp_path / 'sub'
    child.mkdir()
    result = subprocess.run(
        [sys.executable, '-m', 'cron_twinread.cli', '*/5 * * * *', '--libs', 'croniter,apscheduler,cron-parser',
         '--from', '2026-12-01T00:00:00Z', '--json'],
        cwd=child, capture_output=True, text=True, timeout=35,
    )
    report = json.loads(result.stdout)
    assert result.returncode == 0
    assert report['summary'] == {'expressions': 1, 'differ': 0, 'exit_code': 0}
    assert report['libraries'][2] == {
        'name': 'cron-parser', 'status': 'skipped', 'version': None,
        'reason': 'unsupported cron-parser 4.9.0 (requires 5.x)',
    }
    assert report['expressions'][0]['groups'][0]['runs'][0] == '2026-12-01T00:05:00+00:00'


def test_json_and_naive_from():
    result = cli('0 0 1 * MON', '--from', '2026-12-01T00:00:00', '--tz', 'America/New_York', '--json')
    assert result.returncode == 1
    data = json.loads(result.stdout)
    assert data['from'] == '2026-12-01T00:00:00-05:00'
    assert data['summary'] == {'expressions': 1, 'differ': 1, 'exit_code': 1}
    assert len(data['libraries']) == 6
    assert data['expressions'][0]['groups'][0]['runs'][0].endswith('-05:00')


def test_dst_header_names_zone():
    args = ('30 2 * * *', '--tz', 'America/New_York', '--from', '2027-03-13T00:00:00-05:00')
    result = cli(*args)
    assert result.returncode == 1
    lines = result.stdout.splitlines()
    assert lines[0] == 'cron-twinread 0.3.0  from Sat 2027-03-13 00:00-05:00 America/New_York  5 runs each'
    skip_if_node_libraries_missing(result, *args)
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


def test_json_lists_no_expressions_when_fewer_than_two_libraries():
    result = cli('* * * * *', '0 0 * * *', '--libs', 'croniter', '--json')
    assert result.returncode == 2, result.stderr
    report = json.loads(result.stdout)
    assert report['expressions'] == []
    assert report['summary'] == {'expressions': 2, 'differ': 0, 'exit_code': 2}
    text = cli('* * * * *', '--libs', 'croniter')
    assert 'INCONCLUSIVE  * * * * *' in text.stdout


def test_missing_node_libraries_share_one_short_install_hint(tmp_path):
    env = {**os.environ, 'XDG_CACHE_HOME': str(tmp_path / 'cache')}
    args = [sys.executable, '-m', 'cron_twinread.cli', '* * * * *', '--libs',
            'croniter,cron-parser,croner,cron', '--from', '2026-12-01T00:00:00Z']
    result = subprocess.run(args, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=35, check=False)
    assert result.returncode == 2
    assert result.stdout.splitlines()[1:3] == [
        'read by: croniter 7.0.0',
        'skipped: cron-parser, croner, cron — not installed; run: cron-twinread --install-js',
    ]

    data = subprocess.run([*args, '--json'], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=35, check=False)
    assert data.returncode == 2
    assert [lib['reason'] for lib in json.loads(data.stdout)['libraries'][1:]] == [
        'not installed (run cron-twinread --install-js, or run from a project that has it)',
    ] * 3


def test_cron_keeps_leap_day_run_when_next_search_exceeds_its_horizon():
    result = cli('0 0 29 2 *', '--from', '2030-01-01T00:00:00Z', '--count', '2', '--json')
    assert result.returncode == 0
    report = json.loads(result.stdout)
    assert report['summary'] == {'expressions': 1, 'differ': 0, 'exit_code': 0}
    assert report['expressions'][0]['groups'][0]['libraries'] == [
        'croniter', 'apscheduler', 'celery', 'cron-parser', 'croner', 'cron',
    ]
    assert report['expressions'][0]['groups'][0]['runs'] == ['2032-02-29T00:00:00+00:00']


def test_out_of_range_start_is_argument_error():
    for start in ('0001-01-01T00:00:00+05:00', '9997-06-01T00:00:00Z',
                  '9999-12-31T23:00:00', '9994-12-31T23:00:00Z'):
        result = cli('0 0 * * *', '--from', start, '--tz', 'Asia/Tokyo', '--json')
        assert result.returncode == 3, (start, result.stderr)
        assert result.stdout == ''
        assert 'invalid --from' in result.stderr
        assert 'Traceback' not in result.stderr


def test_node_unsupported_timezone_is_argument_error():
    result = cli('0 0 * * *', '--tz', 'Factory', '--from', '2026-12-01T00:00:00Z', '--json')
    assert result.returncode == 3
    assert result.stdout == ''
    assert 'unknown time zone: Factory' in result.stderr


def test_non_iana_zoneinfo_alias_is_argument_error_even_if_node_accepts(monkeypatch, capsys):
    from cron_twinread import cli as cli_module
    from zoneinfo import ZoneInfo

    result = cli('0 0 * * *', '--tz', 'posixrules', '--from', '2026-12-01T00:00:00Z', '--json')
    assert result.returncode == 3
    assert result.stdout == ''
    assert 'unknown time zone: posixrules' in result.stderr

    monkeypatch.setattr(cli_module, 'ZoneInfo', lambda name: ZoneInfo('UTC') if name == 'posixrules' else ZoneInfo(name))
    monkeypatch.setattr(cli_module, '_node_accepts_zone', lambda name: True)
    with pytest.raises(SystemExit) as error:
        cli_module.main(['0 0 * * *', '--tz', 'posixrules', '--from', '2026-12-01T00:00:00Z'])
    assert error.value.code == 3
    captured = capsys.readouterr()
    assert captured.out == ''
    assert 'unknown time zone: posixrules' in captured.err


def test_node_rejected_iana_zone_is_argument_error(monkeypatch, capsys):
    from cron_twinread import cli as cli_module

    monkeypatch.setattr(cli_module, '_node_accepts_zone', lambda name: False)
    with pytest.raises(SystemExit) as error:
        cli_module.main(['0 0 * * *', '--tz', 'UTC', '--from', '2026-12-01T00:00:00Z'])
    assert error.value.code == 3
    captured = capsys.readouterr()
    assert captured.out == ''
    assert 'unknown time zone: UTC' in captured.err


@pytest.mark.parametrize('start', ('0002-01-01T00:00:00Z', '9993-12-31T23:59:00Z'))
def test_supported_year_boundary_reaches_comparison(start):
    result = cli('0 0 * * *', '--from', start, '--libs', 'croniter', '--json')
    assert result.returncode == 2, (start, result.stderr)
    report = json.loads(result.stdout)
    assert report['from'] == start.replace('Z', '+00:00')
    assert report['summary']['expressions'] == 1
    assert 'invalid --from' not in result.stderr
    text = cli('0 0 * * *', '--from', start, '--libs', 'croniter')
    assert 'INCONCLUSIVE  0 0 * * *' in text.stdout, (start, text.stderr)


@pytest.mark.parametrize('start', ('0001-12-31T23:59:00Z', '9994-01-01T00:00:00Z'))
def test_unsupported_year_boundary_is_argument_error(start):
    result = cli('0 0 * * *', '--from', start, '--json')
    assert result.returncode == 3, (start, result.stderr)
    assert result.stdout == ''
    assert 'invalid --from' in result.stderr
    assert 'Traceback' not in result.stderr


def test_impossible_april_31_groups_cron_with_croniter():
    result = cli('0 0 31 4 *', '--from', '2026-12-01T00:00:00Z', '--json')
    assert result.returncode == 1, result.stderr
    report = json.loads(result.stdout)
    assert [library['status'] for library in report['libraries']] == ['ok'] * 6
    groups = report['expressions'][0]['groups']
    rejecting = next(group for group in groups if 'croniter' in group['libraries'])
    assert rejecting['runs'] is None
    assert 'cron' in rejecting['libraries']
    assert 'cron' in rejecting['errors']
    never_runs = next(group for group in groups if 'croner' in group['libraries'])
    assert never_runs['runs'] == []
    assert 'cron' not in never_runs['libraries']


def test_historical_offset_is_rendered_as_hours_and_minutes():
    result = cli('0 0 * * *', '--from', '1800-01-01T00:00:00', '--tz', 'Asia/Tokyo',
                 '--libs', 'croniter')
    assert result.returncode == 2
    assert result.stdout.splitlines()[0].endswith('from Wed 1800-01-01 00:00+09:18 Asia/Tokyo  5 runs each')


def test_text_output_escapes_undecodable_argument_bytes():
    result = subprocess.run(
        [os.fsencode(sys.executable), b'-m', b'cron_twinread.cli', b'\xff',
         b'--from', b'2026-12-01T00:00:00Z', b'--count', b'1',
         b'--libs', b'croniter,apscheduler'],
        capture_output=True, timeout=5, check=False,
    )
    assert result.returncode == 0, result.stderr
    output = result.stdout.decode('utf-8')
    assert 'SAME  \\udcff' in output
    assert 'croniter:' in output and 'apscheduler:' in output
