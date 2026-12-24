from datetime import datetime, timezone

import pytest

from cron_twinread.compare import compare_expression
from cron_twinread.libs import run_libraries


def dt(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def reading(*runs):
    return {'status': 'ok', 'runs': [dt(run) for run in runs]}


def test_group_order_and_fewer_runs():
    a = reading('2026-12-07T00:00:00Z', '2026-12-14T00:00:00Z', '2026-12-21T00:00:00Z')
    b = reading('2027-02-01T00:00:00Z', '2027-03-01T00:00:00Z')
    data = {'cron': a, 'celery': b, 'croner': a, 'apscheduler': b, 'cron-parser': a, 'croniter': a}
    report = compare_expression('0 0 1 * MON', data, dt('2026-12-01T00:00:00Z'), 'UTC')
    assert report['status'] == 'differ'
    assert [g['libraries'] for g in report['groups']] == [['croniter', 'cron-parser', 'croner', 'cron'], ['apscheduler', 'celery']]
    assert report['groups'][1]['kind'] == 'fewer_runs'
    assert report['groups'][1]['first_diff'] == {'index': 0, 'a': '2026-12-07T00:00:00+00:00', 'x': '2027-02-01T00:00:00+00:00'}
    assert report['notes'][0]['code'] == 'day_fields_both_set'


def test_all_kinds():
    base = dt('2026-01-01T00:00:00Z')
    examples = [
        (reading('2026-01-01T01:00:00Z'), {'status': 'rejects', 'error': 'bad'}, 'rejects'),
        ({'status': 'rejects', 'error': 'first'}, reading('2026-01-01T01:00:00Z'), 'accepts'),
        (reading('2026-01-01T01:00:00Z'), reading(), 'never_runs'),
        (reading(), reading('2026-01-01T01:00:00Z'), 'runs_anyway'),
        (reading('2027-03-14T06:30:00Z'), reading('2027-03-14T07:30:00Z'), 'dst'),
        (reading('2026-01-01T01:00:00Z', '2026-01-01T02:00:00Z'), reading('2026-01-01T02:00:00Z'), 'fewer_runs'),
        (reading('2026-01-01T02:00:00Z'), reading('2026-01-01T01:00:00Z', '2026-01-01T02:00:00Z'), 'more_runs'),
        (reading('2026-01-01T01:00:00Z', '2026-01-01T03:00:00Z'), reading('2026-01-01T02:00:00Z', '2026-01-01T03:00:00Z'), 'different_times'),
    ]
    for a, x, kind in examples:
        report = compare_expression('* * * * *', {'croniter': a, 'apscheduler': a, 'celery': x}, base, 'America/New_York')
        assert report['groups'][1]['kind'] == kind


def test_same_rejections_and_first_diff_after_four_runs():
    reject = {'status': 'rejects', 'error': 'one'}
    report = compare_expression('@reboot', {'croniter': reject, 'celery': {'status': 'rejects', 'error': 'two'}}, dt('2026-01-01T00:00:00Z'), 'UTC')
    assert report['status'] == 'same'
    common = [f'2026-01-0{i}T00:00:00Z' for i in range(1, 6)]
    report = compare_expression('0 9 * * 1-5', {'croniter': reading(*common), 'apscheduler': reading(*common[:4], '2026-01-06T00:00:00Z'), 'celery': reading(*common)}, dt('2026-01-01T00:00:00Z'), 'UTC')
    assert report['groups'][1]['first_diff']['index'] == 4


def test_notes():
    for expr, code in [('0 0 * * 7', 'numeric_weekday'), ('0 0 * * * 1', 'six_fields'), ('@daily', 'alias'), ('0 0 L * *', 'extended_syntax')]:
        report = compare_expression(expr, {'croniter': reading(), 'celery': {'status': 'rejects', 'error': 'bad'}}, dt('2026-01-01T00:00:00Z'), 'UTC')
        assert code in [n['code'] for n in report['notes']]


@pytest.mark.parametrize('weekday, numeric', [
    # Only names pick the days; the number is a step or which one in the month.
    ('Mon#1', False), ('Mon-Fri/2', False), ('mon,WED/2', False), ('SUN/2', False),
    # A number picks a day, or the step counts from the library's own first weekday.
    ('0', True), ('7', True), ('Mon,7', True), ('Mon#1,0', True), ('1-Fri/2', True), ('Mon-5/2', True), ('5#2', True), ('*/2', True),
])
def test_numeric_weekday_note_ignores_numbers_after_a_weekday_name(weekday, numeric):
    report = compare_expression(f'0 0 * * {weekday}', {'croniter': reading(), 'celery': {'status': 'rejects', 'error': 'bad'}},
                                dt('2026-01-01T00:00:00Z'), 'UTC')
    assert ('numeric_weekday' in [note['code'] for note in report['notes']]) is numeric


def test_first_diff_reports_extra_run_after_matching_prefix():
    common = ['2026-01-01T01:00:00Z', '2026-01-01T02:00:00Z']
    report = compare_expression('* * * * *', {
        'croniter': reading(*common),
        'apscheduler': reading(*common, '2026-01-01T03:00:00Z'),
    }, dt('2026-01-01T00:00:00Z'), 'UTC')
    assert report['groups'][1]['first_diff'] == {
        'index': 2, 'a': None, 'x': '2026-01-01T03:00:00+00:00',
    }


def test_extra_run_is_not_classified_as_fewer_runs():
    common = ['2026-01-01T01:00:00Z', '2026-01-01T02:00:00Z']
    report = compare_expression('* * * * *', {
        'croniter': reading(*common),
        'apscheduler': reading(*common, '2026-01-01T03:00:00Z'),
    }, dt('2026-01-01T00:00:00Z'), 'UTC')
    assert report['groups'][1]['kind'] != 'fewer_runs'


def test_run_at_start_does_not_count_toward_fewer_runs():
    report = compare_expression('* * * * *', {
        'croniter': reading('2026-01-01T00:00:00Z', '2026-01-01T01:00:00Z', '2026-01-01T02:00:00Z'),
        'apscheduler': reading('2026-01-01T01:00:00Z', '2026-01-01T02:00:00Z'),
    }, dt('2026-01-01T00:00:00Z'), 'UTC')
    assert report['groups'][1]['kind'] != 'fewer_runs'


def test_alias_note_ignores_leading_whitespace():
    report = compare_expression('  @daily', {
        'croniter': reading('2026-01-02T00:00:00Z'),
        'celery': {'status': 'rejects', 'error': 'bad'},
    }, dt('2026-01-01T00:00:00Z'), 'UTC')
    assert 'alias' in [note['code'] for note in report['notes']]


def test_extended_syntax_note_ignores_case():
    report = compare_expression('0 0 1w * *', {
        'croniter': reading('2026-01-02T00:00:00Z'),
        'celery': {'status': 'rejects', 'error': 'bad'},
    }, dt('2026-01-01T00:00:00Z'), 'UTC')
    assert 'extended_syntax' in [note['code'] for note in report['notes']]


@pytest.mark.parametrize('expr, extended', [
    # Quartz style, seconds first: npm cron rejects the ?, cron-parser and croner accept it.
    ('0 0 9 ? * MON', True), ('0 0 9 1 * ?', True), ('0\t0  9\t?\t* \tMON', True),
    ('0 0 9 L * *', True), ('0 0 9 15w * *', True), ('0 0 9 * * MON#1', True), ('0 0 9 * * 5l', True),
    # ? outside the day fields is not accepted everywhere either.
    ('? 9 * * *', True), ('0\t?\t*\t*\t*', True), ('? 0 9 * * *', True),
    # The L in JUL and the W in WED are only names.
    ('0 0 9 1 JUL *', False), ('0 0 9 * * WED', False), ('0 0 9 * * *', False), ('0 0 1 JUL WED', False),
])
def test_extended_syntax_note_covers_six_fields_and_any_question_mark(expr, extended):
    report = compare_expression(expr, {'cron-parser': reading('2026-12-07T09:00:00Z'), 'cron': {'status': 'rejects', 'error': 'bad'}},
                                dt('2026-12-01T00:00:00Z'), 'UTC')
    codes = [note['code'] for note in report['notes']]
    assert ('extended_syntax' in codes) is extended
    assert ('six_fields' in codes) is (len(expr.split()) == 6)


def new_york_kind(expr, start, library):
    start = dt(start)
    results = run_libraries([expr], start, 'America/New_York', 5, ['croniter', 'apscheduler', 'celery'])
    readings = {name: entry['results'][0] for name, entry in results.items()}
    report = compare_expression(expr, readings, start, 'America/New_York')
    group = next(g for g in report['groups'] if library in g['libraries'])
    return group['kind'], group['first_diff']


@pytest.mark.parametrize('weekday_expr, daily_expr, start, saturday, monday, affected', [
    # Spring forward: 2026-03-08 02:00 -> 03:00, so 02:30 does not exist.
    ('30 2 * * 1-5', '30 2 * * *', '2026-03-06T00:00:00-05:00',
     '2026-03-07T02:30:00-05:00', '2026-03-09T02:30:00-04:00', '2026-03-08T03:30:00-04:00'),
    # Fall back: 2026-11-01 02:00 -> 01:00, so 01:30 happens twice.
    ('30 1 * * 1-5', '30 1 * * *', '2026-10-30T00:00:00-04:00',
     '2026-10-31T01:30:00-04:00', '2026-11-02T01:30:00-05:00', '2026-11-01T01:30:00-05:00'),
], ids=['spring_gap', 'fall_fold'])
def test_weekday_numbering_on_dst_weekend_is_not_blamed_on_dst(
        weekday_expr, daily_expr, start, saturday, monday, affected):
    # APScheduler counts weekdays from Monday = 0. Neither run is in the changed hour.
    kind, first = new_york_kind(weekday_expr, start, 'apscheduler')
    assert first == {'index': 1, 'a': monday, 'x': saturday}
    assert kind == 'different_times'
    # The same clock time every day does hit the changed hour.
    results = [new_york_kind(daily_expr, start, name) for name in ('croniter', 'apscheduler', 'celery')]
    kinds = [kind for kind, _ in results if kind]
    assert kinds == ['dst'] * len(kinds) and kinds
    assert any(affected in (first['a'], first['x']) for _, first in results if first)


def test_midnight_run_skipped_the_day_after_spring_forward_is_still_dst():
    # APScheduler misses 2026-03-09 00:00, 21 hours after the change.
    kind, first = new_york_kind('0 0 * * *', '2026-03-08T00:00:00-05:00', 'apscheduler')
    assert first == {'index': 0, 'a': '2026-03-09T00:00:00-04:00', 'x': '2026-03-10T00:00:00-04:00'}
    assert kind == 'dst'


@pytest.mark.parametrize('expr, start, either_field, both_fields', [
    # The 31st is skipped in November, so the next runs come from the Monday or Sunday field alone.
    ('30 1 31 * MON', '2026-10-31T12:00:00-04:00', '2026-11-02T01:30:00-05:00', '2027-05-31T01:30:00-04:00'),
    ('30 1 31 * SUN', '2026-10-31T12:00:00-04:00', '2026-11-01T01:30:00-04:00', '2027-01-31T01:30:00-05:00'),
    # Between the two 01:30s: only the second one is left.
    ('30 1 31 * SUN', '2026-11-01T01:45:00-04:00', '2026-11-01T01:30:00-05:00', '2027-01-31T01:30:00-05:00'),
], ids=['day_after_fold', 'first_0130', 'second_0130'])
def test_day_31_or_weekday_across_fall_back_is_not_blamed_on_dst(expr, start, either_field, both_fields):
    # croniter runs when either day field matches; APScheduler and Celery need both.
    kind, first = new_york_kind(expr, start, 'croniter')
    assert first == {'index': 0, 'a': both_fields, 'x': either_field}
    assert kind == 'more_runs'


@pytest.mark.parametrize('expr, start, first_diff', [
    # Only the second 01:30 is after the start, so Celery has no run in the repeated hour.
    ('30 1 * * *', '2026-11-01T01:30:00-04:00',
     {'index': 0, 'a': '2026-11-01T01:30:00-05:00', 'x': '2026-11-02T01:30:00-05:00'}),
    # Both run at the first 01:30, only croniter at the second. The day fields disagree later, but the repeated hour comes first.
    ('30 1 1 * SUN', '2026-10-31T12:00:00-04:00',
     {'index': 1, 'a': '2026-11-01T01:30:00-05:00', 'x': '2027-08-01T01:30:00-04:00'}),
], ids=['start_in_fold', 'fold_before_day_fields'])
def test_repeated_0130_is_still_dst(expr, start, first_diff):
    assert new_york_kind(expr, start, 'celery') == ('dst', first_diff)


@pytest.mark.parametrize('start, sunday, monday, saturday', [
    ('2026-11-01T00:00:00-04:00', ['2026-11-01T01:30:00-04:00', '2026-11-01T01:30:00-05:00'],
     '2026-11-02T01:30:00-05:00', '2026-11-07T01:30:00-05:00'),
    ('2026-03-08T00:00:00-05:00', ['2026-03-08T01:30:00-05:00'],
     '2026-03-09T01:30:00-04:00', '2026-03-14T01:30:00-04:00'),
], ids=['fall_back', 'spring_forward'])
def test_weekday_numbering_after_shared_runs_at_dst_change_is_not_blamed_on_dst(start, sunday, monday, saturday):
    # Both run at the same instants on the Sunday of the change. APScheduler reads 6,0 as Sunday and Monday.
    kind, first = new_york_kind('30 1 * * 6,0', start, 'apscheduler')
    assert first == {'index': len(sunday), 'a': saturday, 'x': monday}
    assert kind == 'different_times'


def test_day_fields_after_shared_run_in_repeated_hour_are_not_blamed_on_dst():
    # '30 1 1 * 0-1' in libraries that run once in the repeated hour: either day field, then both.
    either = reading('2026-11-01T01:30:00-04:00', '2026-11-02T01:30:00-05:00', '2026-11-08T01:30:00-05:00',
                     '2026-11-09T01:30:00-05:00', '2026-11-15T01:30:00-05:00')
    both = reading('2026-11-01T01:30:00-04:00', '2027-02-01T01:30:00-05:00', '2027-03-01T01:30:00-05:00',
                   '2027-08-01T01:30:00-04:00', '2027-11-01T01:30:00-04:00')
    report = compare_expression('30 1 1 * 0-1', {'cron-parser': either, 'celery': both},
                                dt('2026-10-31T12:00:00-04:00'), 'America/New_York')
    group = report['groups'][1]
    assert group['libraries'] == ['cron-parser']
    assert group['first_diff'] == {'index': 1, 'a': '2027-02-01T01:30:00-05:00', 'x': '2026-11-02T01:30:00-05:00'}
    assert group['kind'] == 'more_runs'


@pytest.mark.parametrize('expr, start, tz, second', [
    # February 29 is a Sunday in 2032, then not again before the search ends in 2037.
    ('0 0 29 2 0', '2032-02-28T00:00:00+05:30', 'Asia/Kolkata', '2033-02-06T00:00:00+05:30'),
    # The same day with 7 for Sunday, which only croniter accepts: compared with Celery reading 0.
    ('0 0 29 2 7', '2032-02-28T00:00:00+05:30', 'Asia/Kolkata', '2033-02-06T00:00:00+05:30'),
    # 2100 is not a leap year, so 2096 has the last February 29 within five years.
    ('0 0 29 2 WED', '2096-02-28T00:00:00+05:30', 'Asia/Kolkata', '2097-02-06T00:00:00+05:30'),
    ('0 0 29 2 TUE', '2028-02-28T00:00:00+00:00', 'UTC', '2029-02-06T00:00:00+00:00'),
], ids=['weekday_0', 'weekday_7', 'before_2100', 'utc'])
def test_leap_day_reading_that_ends_early_skips_the_later_runs(expr, start, tz, second):
    # croniter runs when either day field matches; Celery needs both, so it has only the first February 29.
    start = dt(start)
    either = run_libraries([expr], start, tz, 5, ['croniter'])['croniter']['results'][0]
    both = run_libraries([expr.replace('7', '0')], start, tz, 5, ['celery'])['celery']['results'][0]
    assert len(either['runs']) == 5 and both['runs'] == either['runs'][:1]
    group = compare_expression(expr, {'croniter': either, 'celery': both}, start, tz)['groups'][1]
    assert group['kind'] == 'fewer_runs'
    assert group['first_diff'] == {'index': 1, 'a': second, 'x': None}
    # With the shorter reading as group A, the other one runs more.
    group = compare_expression(expr, {'croniter': both, 'celery': either}, start, tz)['groups'][1]
    assert group['kind'] == 'more_runs'
