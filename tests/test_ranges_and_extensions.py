"""Ranges that wrap around (22-2, FRI-MON) and the L, W and # extensions."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from conftest import skip_or_fail
from cron_twinread.compare import compare_expression
from cron_twinread.libs import LIBRARIES, run_libraries

START = datetime(2027, 1, 5, tzinfo=timezone.utc)  # a Tuesday
DAYS = [START + timedelta(days=n) for n in range(1, 366)]


def read(expr, count=20):
    results = run_libraries([expr], START, 'UTC', count, search_path=Path(__file__).parent)
    for result in results.values():
        if result['status'] == 'skipped':
            skip_or_fail(result['reason'])
    return {name: result['results'][0] for name, result in results.items()}


def codes(expr, readings=None):
    readings = readings or {'croniter': {'status': 'ok', 'runs': [START]}, 'cron': {'status': 'rejects', 'error': 'bad'}}
    return [note['code'] for note in compare_expression(expr, readings, START, 'UTC')['notes']]


def nearest_weekday(day):
    """The W rule: the weekday nearest to day, without leaving its month."""
    if day.weekday() == 5:
        return day - timedelta(days=1) if day.day > 1 else day + timedelta(days=2)
    if day.weekday() == 6:
        after = day + timedelta(days=1)
        return after if after.month == day.month else day - timedelta(days=2)
    return day


HOURS = [START + timedelta(hours=n) for n in range(1, 24 * 60)]


@pytest.mark.parametrize('expr, accepted_by, expected', [
    ('0 22-2 * * *', {'croniter', 'celery'}, [t for t in HOURS if t.hour >= 22 or t.hour <= 2]),
    ('0 22-2/2 * * *', {'croniter', 'celery'}, [t for t in HOURS if t.hour in (22, 0, 2)]),
    ('0 0 * * FRI-MON', {'croniter', 'celery'}, [t for t in DAYS if t.weekday() in (4, 5, 6, 0)]),
    ('0 0 * * SAT-SUN', {'croniter', 'apscheduler', 'celery', 'croner'}, [t for t in DAYS if t.weekday() in (5, 6)]),
    ('0 0 * * SUN-MON', set(LIBRARIES) - {'apscheduler'}, [t for t in DAYS if t.weekday() in (6, 0)]),
    ('0 0 28-3 * *', {'croniter', 'celery'}, [t for t in DAYS if t.day >= 28 or t.day <= 3]),
    ('0 0 1 NOV-FEB *', {'croniter', 'celery'}, None),
])
def test_wrapping_range_is_read_or_rejected_and_explained(expr, accepted_by, expected):
    readings = read(expr)
    assert {name for name, reading in readings.items() if reading['status'] == 'ok'} == accepted_by
    assert all(reading['error'] for reading in readings.values() if reading['status'] == 'rejects')
    for name in accepted_by:
        runs = readings[name]['runs']
        if expected is None:
            assert {t.month for t in runs} == {11, 12, 1, 2}
        else:
            assert runs == expected[:20]
    assert 'wrapping_range' in codes(expr, readings)


@pytest.mark.parametrize('expr, accepted_by, expected', [
    ('0 0 15W * *', {'croniter', 'croner'}, [t for t in DAYS if t == nearest_weekday(t.replace(day=15))]),
    ('0 0 1W * *', {'croniter', 'croner'}, [t for t in DAYS if t == nearest_weekday(t.replace(day=1))]),
    ('0 0 L * *', {'croniter', 'cron-parser', 'croner'}, [t for t in DAYS if (t + timedelta(days=1)).day == 1]),
    ('0 0 * * 5#3', {'croniter', 'cron-parser', 'croner'}, [t for t in DAYS if t.weekday() == 4 and 15 <= t.day <= 21]),
    ('0 0 * * 5L', {'cron-parser', 'croner'}, [t for t in DAYS if t.weekday() == 4 and (t + timedelta(days=7)).month != t.month]),
])
def test_extension_is_read_or_rejected_and_explained(expr, accepted_by, expected):
    readings = read(expr, 10)
    assert {name for name, reading in readings.items() if reading['status'] == 'ok'} == accepted_by
    for name in accepted_by:
        assert readings[name]['runs'] == expected[:10]
    assert 'extended_syntax' in codes(expr, readings)


@pytest.mark.parametrize('expr', [
    '0 0 * * FRIW',      # Celery only looks at the first three letters: every Friday
    '0 0 1 JAN#1 *',     # APScheduler and Celery ignore the #1
    '0 0 1 JANL *',
    '0 0 15W * * 0',     # croniter: six fields with seconds last
    '0 0 * * 5#3 0',
])
def test_extension_that_only_some_libraries_read_is_explained(expr):
    readings = read(expr, 5)
    assert {reading['status'] for reading in readings.values()} == {'ok', 'rejects'}
    assert 'extended_syntax' in codes(expr, readings)


def test_ignored_occurrence_is_explained():
    # APScheduler and Celery accept FRI#3 but run every Friday, so "not accepted" would not explain it.
    readings = read('0 0 * * FRI#3', 5)
    assert readings['apscheduler']['runs'] == readings['celery']['runs'] == [t for t in DAYS if t.weekday() == 4][:5]
    note, = compare_expression('0 0 * * FRI#3', readings, START, 'UTC')['notes']
    assert note['code'] == 'extended_syntax' and 'ignore' in note['text']


def test_range_of_one_value_is_explained():
    # croniter goes all the way around.
    readings = read('0 5-5 * * *', 5)
    assert [t.hour for t in readings['croniter']['runs']] == [1, 2, 3, 4, 5]
    assert {t.hour for t in readings['celery']['runs']} == {5}
    assert 'wrapping_range' in codes('0 5-5 * * *', readings)


@pytest.mark.parametrize('expr', [
    '0 0 L-3 * *', '0 0 W * *', '0 0 15#2 * *', '0 0 * * L', '0 0 * * #', '0 0 * * 5#6', '0 0 * * 5W', '0 L * * *', '0 0 * L *',
])
def test_syntax_no_library_supports_is_rejected_by_all(expr):
    readings = read(expr)
    assert all(reading['status'] == 'rejects' and reading['error'] for reading in readings.values())
    assert compare_expression(expr, readings, START, 'UTC')['status'] == 'same'


@pytest.mark.parametrize('expr, wraps', [
    ('0\t22-02\t*\t*\t*', True), ('0 1,22-2/2 * * *', True), ('0 0 * * fri-Mon/2', True), ('0 0 * * FRIDAY-MONDAY', True),
    ('0 0 * * MON-SUN', True), ('0 0 * * 6-0', True), ('0 0 * * 7-1', True), ('0 0 * * SAT-0', True), ('0 0 0 28-3 * *', True),
    ('0 0 * * MON-FRI', False), ('0 0 * * 0-6', False), ('0 0 * * 5-7', False), ('0 0 * * FRI-7', False),
    ('0 9-17/2 1-7 JAN-DEC *', False), ('0 0 L-3 * *', False), ('0 0 * * FOO-BAR', False), ('0 0 * * MON#3-1', False),
    ('0 22- * * *', False), ('0 -2 * * *', False), ('0 ' + '9' * 5000 + '-2 * * *', False), ('22-2', False), ('* * * * * * 5-1', False),
])
def test_wrapping_range_note(expr, wraps):
    assert ('wrapping_range' in codes(expr)) is wraps


@pytest.mark.parametrize('expr', [
    '0 0 1 JUL,APRIL,july WED', '0 0 * * Wednesday', '0 0 * * Wed-Fri/2', '0 0 0 1 JUL WED',
])
def test_letters_of_a_name_are_not_extensions(expr):
    assert 'extended_syntax' not in codes(expr)
