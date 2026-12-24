"""Public CLI contracts shared with the other twinread commands."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


BASE = [sys.executable, '-m', 'cron_twinread.cli']
START = ['--from', '2026-12-01T00:00:00Z', '--count', '1']


def invoke(*args, input=None, env=None):
    return subprocess.run([*BASE, *args], input=input, text=True, capture_output=True,
                          timeout=35, env=env)


def test_version_is_available_without_expression():
    result = invoke('--version')
    assert (result.returncode, result.stdout, result.stderr) == (0, 'cron-twinread 0.3.1\n', '')


def test_file_and_positional_expressions_are_all_compared_in_order(tmp_path):
    path = tmp_path / 'schedules.txt'
    path.write_bytes(b'0 9 * * *\r\n\r\n  \r0 12 * * *\n')
    result = invoke('0 6 * * *', '--file', str(path), '--libs', 'croniter,apscheduler',
                    *START, '--json')
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report['summary'] == {'expressions': 3, 'differ': 0, 'exit_code': 0}
    assert [row['expr'] for row in report['expressions']] == [
        '0 6 * * *', '0 9 * * *', '0 12 * * *',
    ]


def test_stdin_file_reads_multiple_expressions(tmp_path):
    result = invoke('--file', '-', '--libs', 'croniter,apscheduler', *START, '--json',
                    input='0 7 * * *\r0 8 * * *\n')
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report['summary']['expressions'] == 2
    assert [row['expr'] for row in report['expressions']] == ['0 7 * * *', '0 8 * * *']


@pytest.mark.parametrize('stdin', [False, True], ids=['file', 'stdin'])
def test_file_line_with_any_field_separator_is_one_expression(tmp_path, stdin):
    # Every library splits fields on these, so only a line ending may separate expressions.
    lines = ['0\t9 \t *  *\tMon-Fri', '0\f9 * jan Mon-Fri', '0\v9 * JAN mon-FRI']
    content = '\n'.join(lines) + '\n'
    path = tmp_path / 'schedules.txt'
    path.write_text(content, encoding='utf-8')
    result = invoke('--file', '-' if stdin else str(path), '--libs', 'croniter,apscheduler,celery',
                    *START, '--json', input=content if stdin else None)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert [row['expr'] for row in report['expressions']] == lines
    assert [row['groups'][0]['runs'] for row in report['expressions']] == [
        ['2026-12-01T09:00:00+00:00'], ['2027-01-01T09:00:00+00:00'], ['2027-01-01T09:00:00+00:00'],
    ]


@pytest.mark.parametrize('stdin', [False, True], ids=['file', 'stdin'])
def test_file_byte_order_mark_is_not_part_of_the_first_expression(tmp_path, stdin):
    # Windows editors write one. JavaScript counts it as white space and Python does not, so it caused a false DIFF.
    content = '\ufeff0\t9  * * *\r\n0 10 * * *\r\n'
    path = tmp_path / 'schedules.txt'
    path.write_bytes(content.encode('utf-8'))
    result = invoke('--file', '-' if stdin else str(path), '--libs', 'croniter,apscheduler,celery',
                    *START, '--json', input=content if stdin else None)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert [row['expr'] for row in report['expressions']] == ['0\t9  * * *', '0 10 * * *']
    assert [row['groups'][0]['runs'] for row in report['expressions']] == [
        ['2026-12-01T09:00:00+00:00'], ['2026-12-01T10:00:00+00:00'],
    ]


def test_unreadable_file_is_one_line_usage_error(tmp_path):
    missing = tmp_path / 'missing.txt'
    result = invoke('--file', str(missing), '--json')
    assert result.returncode == 3
    assert result.stdout == ''
    assert result.stderr.startswith(f'cron-twinread: error: cannot read --file {missing}: ')
    assert 'usage:' not in result.stderr


@pytest.mark.parametrize(('expr', 'libs', 'exit_code', 'differ'), [
    ('0 9 * * *', 'croniter,apscheduler', 0, 0),
    ('0 0 1 * MON', 'croniter,apscheduler', 1, 1),
    ('0 9 * * *', 'croniter', 2, 0),
])
def test_json_summary_records_actual_exit_code(expr, libs, exit_code, differ):
    result = invoke(expr, '--libs', libs, *START, '--json')
    assert result.returncode == exit_code, result.stderr
    assert json.loads(result.stdout)['summary'] == {
        'expressions': 1, 'differ': differ, 'exit_code': exit_code,
    }


def test_json_preserves_non_ascii_expression():
    result = invoke('0 0 * * * 中文', '--libs', 'croniter,apscheduler', *START, '--json')
    assert result.returncode == 0, result.stderr
    assert '中文' in result.stdout
    assert json.loads(result.stdout)['expressions'][0]['expr'] == '0 0 * * * 中文'


@pytest.mark.parametrize(('args', 'message'), [
    (['* * * * *', '--libs', ''], '--libs is empty'),
    (['* * * * *', '--libs', ' CRONITER '],
     'unknown library in --libs: CRONITER (known: croniter, apscheduler, celery, cron-parser, croner, cron)'),
    (['* * * * *', '--tz', 'Mars/Olympus'], 'unknown time zone: Mars/Olympus'),
    (['* * * * *', '--count', '0'], '--count must be between 1 and 20'),
    (['* * * * *', '--from', 'bad'], 'invalid --from ISO8601 value'),
])
def test_semantic_errors_include_value_without_usage(args, message):
    result = invoke(*args)
    assert result.returncode == 3
    assert result.stdout == ''
    assert result.stderr.startswith('cron-twinread: error: ')
    assert message in result.stderr
    assert 'usage:' not in result.stderr


def test_syntax_error_still_prints_usage():
    result = invoke('--unknown-option')
    assert result.returncode == 3
    assert result.stdout == ''
    assert result.stderr.startswith('usage: cron-twinread')


def test_missing_npm_has_uniform_error_prefix():
    env = {**os.environ, 'PATH': str(Path(sys.executable).parent)}
    result = invoke('--install-js', env=env)
    assert result.returncode == 3
    assert result.stdout == ''
    assert 'cron-twinread: error: --install-js failed: npm not found\n' in result.stderr


def test_npm_nonzero_exit_reports_failure(monkeypatch, capsys, tmp_path):
    from cron_twinread import libs

    monkeypatch.setenv('XDG_CACHE_HOME', str(tmp_path))
    monkeypatch.setattr(libs.shutil, 'which', lambda name: '/usr/bin/npm')
    monkeypatch.setattr(libs.subprocess, 'run', lambda *args, **kwargs: subprocess.CompletedProcess(args, 7))
    assert libs.install_js() is False
    stderr = capsys.readouterr().err
    assert 'cron-twinread: error: --install-js failed: npm exited with status 7' in stderr


def test_missing_python_package_reason_explains_import_failure(monkeypatch):
    from datetime import datetime, timezone
    from importlib.metadata import PackageNotFoundError
    from cron_twinread import libs

    def absent(_name):
        raise PackageNotFoundError('croniter')

    monkeypatch.setattr(libs, 'version', absent)
    result = libs.run_libraries(['* * * * *'], datetime(2026, 12, 1, tzinfo=timezone.utc),
                                'UTC', 1, ['croniter'])
    assert result['croniter']['status'] == 'skipped'
    assert result['croniter']['reason'] == 'import failed: No package metadata was found for croniter'
