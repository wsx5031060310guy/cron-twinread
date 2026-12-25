"""Reading a crontab file: which lines are schedules, in which zone, and what may be printed."""

import json
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

import pytest

from cron_twinread import cli as cli_module
from cron_twinread.crontab import parse_crontab

BASE = [sys.executable, '-m', 'cron_twinread.cli']
START = ['--from', '2026-12-01T00:00:00Z']
PYTHON_LIBS = ['--libs', 'croniter,apscheduler,celery']
SAMPLE = '# backup\nSHELL=/bin/bash\n0 3 * * * /usr/bin/backup.sh\n@daily /x\n'


def run(*args, input=None):
    return subprocess.run([*BASE, *args], input=input, capture_output=True, timeout=60, check=False)


@pytest.fixture
def crontab(tmp_path):
    def invoke(content, *args, libs=PYTHON_LIBS):
        path = tmp_path / 'crontab'
        path.write_bytes(content if isinstance(content, bytes) else content.encode('utf-8'))
        result = run('--crontab', str(path), *START, *libs, *args)
        assert b'Traceback' not in result.stderr
        result.out, result.err = result.stdout.decode('utf-8'), result.stderr.decode('utf-8')
        return result
    return invoke


def lines_and_exprs(result):
    return [(row['line'], row['expr']) for row in json.loads(result.out)['expressions']]


def test_comments_and_settings_are_not_schedules(crontab):
    result = crontab(SAMPLE, '--json', libs=['--libs', 'croniter,celery'])
    assert (result.returncode, result.err) == (0, '')
    report = json.loads(result.out)
    assert report['summary'] == {'expressions': 2, 'differ': 0, 'exit_code': 0,
                                 'schedules': 2, 'skipped_lines': 2, 'malformed_lines': 0}
    assert report['crontab'] == {'skipped': {'blank': 0, 'comment': 1, 'environment': 1, 'reboot': 0},
                                 'reboot_lines': [], 'malformed': []}
    assert [(row['line'], row['source'], row['expr']) for row in report['expressions']] == [
        (3, '0 3 * * *', '0 3 * * *'), (4, '@daily', '0 0 * * *')]
    assert [row['groups'][0]['runs'][0] for row in report['expressions']] == [
        '2026-12-01T03:00:00+00:00', '2026-12-02T00:00:00+00:00']


def test_text_marks_the_line_that_differs(crontab):
    result = crontab('0 0 1 * MON /x\n0 3 * * * /y\n')
    assert result.returncode == 1
    lines = result.out.splitlines()
    assert 'line 1: DIFF  0 0 1 * MON  2 different readings' in lines
    assert 'line 2: SAME  0 3 * * *' in lines
    assert lines[-2:] == ['1 of 2 expressions read differently.', 'Read 2 schedules; skipped 0 lines.']
    report = json.loads(crontab('0 0 1 * MON /x\n0 3 * * * /y\n', '--json').out)
    assert [(row['line'], row['status']) for row in report['expressions']] == [(1, 'differ'), (2, 'same')]


def test_whitespace_line_endings_and_command_characters(crontab):
    content = ('﻿  0\t1 *  * *\techo "a%b" # not a comment\r\n'
               '\t# comment\r\n'
               ' \t\r\n'
               'OPTS="--when=1 2 3 * * *"\r\n'
               "  'MY VAR' = 'a=b'\r\n"
               '0 2 * * * X=1 /run --at=5\r\n'
               '0 3 * * * /last')
    result = crontab(content, '--json', '--show-commands')
    assert (result.returncode, result.err) == (0, '')
    report = json.loads(result.out)
    assert [(row['line'], row['source'], row['expr'], row['command']) for row in report['expressions']] == [
        (1, '0\t1 *  * *', '0 1 * * *', 'echo "a%b" # not a comment'),
        (6, '0 2 * * *', '0 2 * * *', 'X=1 /run --at=5'),
        (7, '0 3 * * *', '0 3 * * *', '/last')]
    assert report['crontab']['skipped'] == {'blank': 1, 'comment': 1, 'environment': 2, 'reboot': 0}


def test_command_that_is_not_utf8_is_accepted(crontab):
    result = crontab(b'0 3 * * * echo \xff\n', '--show-commands')
    assert result.returncode == 0
    assert '  command: echo \\udcff' in result.out.splitlines()


def test_stdin():
    result = run('--crontab', '-', *START, *PYTHON_LIBS, '--json', input=b'\xef\xbb\xbf\r\n0 3 * * * echo \xff\r\n')
    assert (result.returncode, result.stderr) == (0, b'')
    row = json.loads(result.stdout)['expressions'][0]
    assert (row['line'], row['expr']) == (2, '0 3 * * *')


def test_cron_tz_applies_until_the_next_one_and_tz_does_not(crontab):
    content = ('0 9 * * * /default\nCRON_TZ=Asia/Tokyo\nTZ=Europe/Paris\n0 9 * * * /tokyo\n'
               'CRON_TZ = "America/New_York"\n30 1 1 11 * /new-york\nCRON_TZ=\n0 9 * * * /default-again\n')
    result = crontab(content, '--tz', 'Asia/Taipei', '--count', '1', '--json')
    rows = json.loads(result.out)['expressions']
    assert [(row['line'], row['tz'], row['groups'][0]['runs']) for row in rows] == [
        (1, 'Asia/Taipei', ['2026-12-01T09:00:00+08:00']),
        (4, 'Asia/Tokyo', ['2026-12-02T09:00:00+09:00']),
        (6, 'America/New_York', ['2027-11-01T01:30:00-04:00']),
        (8, 'Asia/Taipei', ['2026-12-01T09:00:00+08:00'])]
    text = crontab(content, '--tz', 'Asia/Taipei', '--count', '1').out.splitlines()
    assert text[text.index('line 4: SAME  0 9 * * *  CRON_TZ=Asia/Tokyo') + 1] == '     Wed 2026-12-02 09:00+09:00'
    assert 'line 1: SAME  0 9 * * *' in text


@pytest.mark.parametrize('zone', ['Mars/Olympus', 'America', '../UTC', 'Factory'])
def test_unknown_cron_tz_names_its_line(crontab, zone):
    result = crontab(f'0 3 * * * /x\n\nCRON_TZ={zone}\n0 4 * * * /y\n', '--json')
    assert (result.returncode, result.out) == (3, '')
    assert result.err == f'cron-twinread: error: --crontab line 3: unknown time zone in CRON_TZ: {zone}\n'


@pytest.mark.parametrize('content', [
    '0 3 * * * /dump --password=abc123\n',
    '@daily /dump --password=abc123\n@reboot /dump --password=abc123\n',
    'PASSWORD=abc123\n0 3 * * * /x\n',
    '0 3 * * /dump --password=abc123\n0 4 * * * /x\n',         # one field short
    '0 3 * * abc123\n0 4 * * * /x\n',
    'mysqldump -u root -pabc123 db > out\n0 4 * * * /x\n',     # no schedule at all
    '@every --password=abc123\n@abc123 /x\n0 4 * * * /x\n',
    'CRON_TZ=UTC 0 3 * * * /dump --password=abc123\n',         # one setting, as cron reads it
    '0 3 * * * root /dump --password=abc123\n',
])
@pytest.mark.parametrize('options', [(), ('--json',), ('--system',), ('--system', '--json')], ids=' '.join)
def test_commands_and_settings_are_never_printed_by_default(crontab, content, options):
    result = crontab(content, *options)
    assert 'abc123' not in result.out + result.err
    assert result.out + result.err


def test_show_commands(crontab):
    content = '0 3 * * * root /dump --password=abc123\n'
    assert '  command: root /dump --password=abc123' in crontab(content, '--show-commands').out.splitlines()
    lines = crontab(content, '--show-commands', '--system').out.splitlines()
    assert lines[lines.index('  user: root') + 1] == '  command: /dump --password=abc123'
    row = json.loads(crontab(content, '--show-commands', '--system', '--json').out)['expressions'][0]
    assert (row['user'], row['command']) == ('root', '/dump --password=abc123')


def test_system_format_is_hinted_at_but_not_assumed(crontab):
    content = '0 3 * * * /x\n0 4 * * * root /y\n'
    result = crontab(content)
    assert result.returncode == 0
    assert result.err.startswith('cron-twinread: warning: line 2 looks like the /etc/crontab format')
    assert '--system' in result.err
    # With --system, line 1 has a user name but no command.
    result = crontab(content, '--system', '--json')
    assert result.returncode == 3
    assert result.err == ('cron-twinread: error: --crontab line 1: '
                          'expected a user name and a command after the schedule\n')
    assert lines_and_exprs(result) == [(2, '0 4 * * *')]
    assert crontab('0 3 * * * rootkit-check now\n0 4 * * * root\n').err == ''


@pytest.mark.parametrize(('path', 'hint'), [
    ('/etc/crontab', True), ('/etc/cron.d/jobs', True), ('/home/me/crontab', False)])
def test_system_path_is_hinted_at(monkeypatch, capsys, path, hint):
    monkeypatch.setattr(cli_module, 'read_crontab', lambda _path: '0 3 * * * someone /x\n')
    assert cli_module.main(['--crontab', path, *START, *PYTHON_LIBS]) == 0
    assert ('looks like the /etc/crontab format' in capsys.readouterr().err) is hint


@pytest.mark.parametrize(('alias', 'expr'), [
    ('@hourly', '0 * * * *'), ('@daily', '0 0 * * *'), ('@midnight', '0 0 * * *'), ('@weekly', '0 0 * * 0'),
    ('@monthly', '0 0 1 * *'), ('@yearly', '0 0 1 1 *'), ('@annually', '0 0 1 1 *')])
def test_alias_is_expanded(alias, expr):
    entry, = parse_crontab(f'{alias}\t/x\n')['entries']
    assert (entry['source'], entry['expr'], entry['command']) == (alias, expr, '/x')


def test_alias_and_its_fields_are_both_shown(crontab):
    result = crontab('@weekly /x\n@reboot /y\n')
    assert result.returncode == 1  # APScheduler counts weekday 0 as Monday
    lines = result.out.splitlines()
    assert 'line 1: DIFF  @weekly (0 0 * * 0)  2 different readings' in lines
    assert lines[-2:] == ['Read 1 schedule; skipped 1 line (1 @reboot).',
                          '@reboot has no fixed time, so it is not compared: line 2.']


@pytest.mark.parametrize('options', [(), ('--json',)], ids=['text', 'json'])
def test_malformed_lines_are_reported_and_the_rest_is_compared(crontab, options):
    result = crontab('0 3 * *\n0 3 * * /x y\n0 3 * * *\n@daily\n@fortnightly /x\n0 0 1 * MON /ok\n', *options)
    assert result.returncode == 3
    prefix = 'cron-twinread: error: --crontab line '
    assert result.err.splitlines() == [
        prefix + '1: expected five schedule fields, found 4',
        prefix + '2: expected five schedule fields, but word 5 (day of week) is not one',
        prefix + '3: no command after the schedule',
        prefix + '4: no command after the schedule',
        prefix + '5: unknown @ name (known: @reboot, @hourly, @daily, @midnight, @weekly, @monthly, '
                 '@yearly, @annually)']
    if options:
        report = json.loads(result.out)
        assert lines_and_exprs(result) == [(6, '0 0 1 * MON')]
        assert report['summary'] == {'expressions': 1, 'differ': 1, 'exit_code': 3,
                                     'schedules': 1, 'skipped_lines': 0, 'malformed_lines': 5}
        assert [problem['line'] for problem in report['crontab']['malformed']] == [1, 2, 3, 4, 5]
    else:
        assert 'line 6: DIFF  0 0 1 * MON  2 different readings' in result.out.splitlines()
        assert 'Malformed and not compared: line 1, 2, 3, 4, 5.' in result.out.splitlines()


@pytest.mark.parametrize(('content', 'counts'), [
    ('', 'skipped 0 lines, 0 malformed'),
    ('# only\nA=1\n\n@reboot /x\n', 'skipped 4 lines (1 blank, 1 comment, 1 environment, 1 @reboot), 0 malformed'),
    ('0 3 * *\n', 'skipped 0 lines, 1 malformed')])
def test_file_without_a_schedule_is_an_error(crontab, content, counts):
    result = crontab(content)
    assert (result.returncode, result.out) == (3, '')
    message = result.err.splitlines()[-1]
    assert message.startswith('cron-twinread: error: no schedule to compare in --crontab ')
    assert message.endswith(counts)


@pytest.mark.parametrize(('args', 'message'), [
    (('0 3 * * *', '--crontab', 'x'), '--crontab cannot be combined with EXPR or --file'),
    (('--file', 'x', '--crontab', 'x'), '--crontab cannot be combined with EXPR or --file'),
    (('0 3 * * *', '--system'), '--system and --show-commands need --crontab'),
    (('0 3 * * *', '--show-commands'), '--system and --show-commands need --crontab'),
    (('--crontab', 'no/such/file'), 'cannot read --crontab no/such/file: ')])
def test_argument_errors(args, message):
    result = run(*args)
    assert (result.returncode, result.stdout) == (3, b'')
    assert f'cron-twinread: error: {message}' in result.stderr.decode()


def test_one_library_is_inconclusive(crontab):
    result = crontab(SAMPLE, libs=['--libs', 'croniter'])
    assert result.returncode == 2
    assert 'line 3: INCONCLUSIVE  0 3 * * *' in result.out.splitlines()
    report = json.loads(crontab(SAMPLE, '--json', libs=['--libs', 'croniter']).out)
    assert (report['expressions'], report['summary']['schedules']) == ([], 2)


def test_library_that_fails_in_one_zone_is_skipped_in_all(monkeypatch):
    # For example when Node times out for the second zone only.
    def fake(expressions, start, tz, count, selected):
        ok = {'status': 'ok', 'version': '1', 'reason': None,
              'results': [{'status': 'ok', 'runs': [tz, expr]} for expr in expressions]}
        bad = {'status': 'skipped', 'version': None, 'reason': 'node timed out'}
        return {'croniter': ok, 'croner': bad if tz == 'Asia/Tokyo' else ok}

    monkeypatch.setattr(cli_module, 'run_libraries', fake)
    entries = [{'expr': 'a', 'tz': None}, {'expr': 'b', 'tz': 'Asia/Tokyo'}, {'expr': 'c', 'tz': 'UTC'}]
    result = cli_module._run_crontab(entries, None, 'UTC', 1, None)
    assert [reading['runs'] for reading in result['croniter']['results']] == [
        ['UTC', 'a'], ['Asia/Tokyo', 'b'], ['UTC', 'c']]
    assert (result['croner']['status'], result['croner']['reason']) == ('skipped', 'node timed out')


# Recorded with 0.3.1, before --crontab existed.
BASELINE = json.loads(Path(__file__).with_name('cli_baseline.json').read_text(encoding='utf-8'))


@pytest.mark.parametrize('case', BASELINE, ids=lambda case: case['id'])
def test_expressions_and_file_output_is_unchanged(tmp_path, case):
    path = tmp_path / 'list.txt'
    if case['file'] is not None:
        path.write_bytes(case['file'].encode('utf-8'))
    result = run(*(arg.replace('{file}', str(path)) for arg in case['args']))
    expected = case['stdout'].replace('0.3.1', version('cron-twinread'))
    assert (result.returncode, result.stdout, result.stderr) == (
        case['returncode'], expected.encode('utf-8'), case['stderr'].encode('utf-8'))
