"""Additional CLI argument errors that the main CLI tests do not cover."""

import subprocess
import sys


def run_cli(*args):
    return subprocess.run(
        [sys.executable, '-m', 'cron_twinread.cli', '* * * * *', *args],
        capture_output=True, text=True, timeout=10,
    )


def test_negative_count_reports_range_error():
    result = run_cli('--count', '-1')
    assert result.returncode == 3
    assert result.stdout == ''
    assert '--count must be between 1 and 20' in result.stderr


def test_non_integer_count_reports_argument_error():
    result = run_cli('--count', 'nope')
    assert result.returncode == 3
    assert result.stdout == ''
    assert 'usage: cron-twinread' in result.stderr
    assert 'argument --count: invalid int value' in result.stderr


def test_empty_library_between_names_reports_error():
    result = run_cli('--libs', 'croniter,,apscheduler')
    assert result.returncode == 3
    assert result.stdout == ''
    assert '--libs is empty' in result.stderr
