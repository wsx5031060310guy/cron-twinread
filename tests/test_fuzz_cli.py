"""Bounded, offline fuzzing of the public command line boundary."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from hypothesis import given, settings, strategies as st
import pytest


START = '2026-12-01T00:00:00Z'
BASE = [sys.executable, '-m', 'cron_twinread.cli']
COMMON = ['--from', START, '--count', '1', '--libs', 'croniter,apscheduler', '--json']
SCALARS = st.characters(blacklist_categories=('Cs',), blacklist_characters='\x00')
CONTROLS = st.sampled_from(['\t', '\n', '\r', '\x01', '\x1b', '\x7f', '\u2028', '\u200d'])
EXPRESSIONS = st.one_of(
    st.text(alphabet=st.one_of(SCALARS, CONTROLS), max_size=80),
    st.text(alphabet=SCALARS, min_size=1000, max_size=1500),
)


def invoke(*args, env=None):
    return subprocess.run([*BASE, *args], capture_output=True, timeout=60, check=False,
                          env=env)


def assert_report(result, expression):
    assert result.returncode in (0, 1, 2, 3), result.stderr
    assert b'Traceback' not in result.stderr
    if result.returncode == 3:
        assert result.stdout == b''
        return
    report = json.loads(result.stdout.decode('utf-8'))
    assert set(report) >= {'tool', 'version', 'from', 'tz', 'count', 'libraries',
                           'expressions', 'summary'}
    assert report['tool'] == 'cron-twinread'
    assert report['count'] == 1
    assert report['tz'] == 'UTC'
    assert report['expressions'][0]['expr'] == expression
    assert report['summary']['expressions'] == 1
    assert set(report['summary']) == {'expressions', 'differ', 'exit_code'}
    assert report['summary']['exit_code'] == result.returncode
    assert set(report['expressions'][0]) >= {'expr', 'status', 'notes', 'groups'}
    assert report['expressions'][0]['status'] in ('same', 'differ')
    assert report['expressions'][0]['groups']
    assert all(set(group) >= {'label', 'libraries', 'kind', 'kind_text', 'runs',
                              'errors', 'first_diff'} for group in report['expressions'][0]['groups'])
    assert all(set(lib) >= {'name', 'status', 'version', 'reason'} for lib in report['libraries'])
    assert [lib['name'] for lib in report['libraries']] == ['croniter', 'apscheduler']


@pytest.mark.parametrize('expression', ['--version', '-h', '--help', '--install-js'])
def test_option_like_expression_is_compared_as_data(expression):
    # A broken invocation must not be able to run npm during this test.
    env = {**os.environ, 'PATH': str(Path(sys.executable).parent)}
    result = invoke(*COMMON, '--', expression, env=env)
    assert result.returncode != 3, result.stderr
    assert_report(result, expression)


@settings(max_examples=25, deadline=None, database=None)
@given(EXPRESSIONS)
def test_arbitrary_expression_never_crashes_and_json_report_is_complete(expression):
    assert_report(invoke(*COMMON, '--', expression), expression)


@settings(max_examples=25, deadline=None, database=None)
@given(st.text(alphabet=st.one_of(SCALARS, CONTROLS), max_size=100))
def test_arbitrary_start_is_report_or_argument_error(start):
    result = invoke('* * * * *', '--from', start, '--count', '1',
                    '--libs', 'croniter,apscheduler', '--json')
    assert_report(result, '* * * * *')


@settings(max_examples=25, deadline=None, database=None)
@given(st.sampled_from(['\n', '\r\n', '\r']),
       st.sampled_from(['utf-8', 'utf-8-sig', 'utf-16-le']),
       st.sampled_from(['* * * * *', '0 9 * * MON', '0 0 * * ☃']))
def test_file_fed_expression_preserves_newlines_and_encoding(newline, encoding, expression):
    source = expression + newline + '0 0 * * *'
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'schedule.txt'
        path.write_bytes(source.encode(encoding))
        decoded = path.read_bytes().decode(encoding)
        assert_report(invoke(*COMMON, '--', decoded), decoded)


@settings(max_examples=25, deadline=None, database=None)
@given(st.binary(min_size=1, max_size=30).filter(lambda value: b'\x00' not in value))
def test_file_fed_invalid_utf8_is_handled_without_traceback(raw):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'schedule.bin'
        path.write_bytes(raw)
        decoded = path.read_bytes().decode('utf-8', errors='surrogateescape')
        assert_report(invoke(*COMMON, '--', decoded), decoded)
        plain = invoke(*COMMON[:-1], '--', decoded)
        assert plain.returncode in (0, 1, 2)
        assert b'Traceback' not in plain.stderr
        plain.stdout.decode('utf-8')
