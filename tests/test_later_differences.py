"""Libraries that agree on the first N runs are compared again on the first run of each of the next 35 days."""

import json
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from conftest import skip_or_fail
from cron_twinread import cli as cli_module
from cron_twinread import libs
from cron_twinread.compare import compare_expression, compare_later

ROOT = Path(__file__).parent
PYTHON_LIBS = ('croniter', 'apscheduler', 'celery')
OFFICE_HOURS = '*/30 9-17 * * 1-5'


def dt(value):
    return datetime.fromisoformat(value)


def cli(*args):
    result = subprocess.run([sys.executable, '-m', 'cron_twinread.cli', *args], cwd=ROOT,
                            capture_output=True, text=True, timeout=60, check=False)
    assert 'Traceback' not in result.stderr
    return result


def test_monday_to_saturday_differs_on_the_first_sunday():
    args = ('0 9 * * 1-6', '--from', '2026-12-01T00:00:00Z')
    result = cli(*args)
    assert result.returncode == 1
    lines = result.stdout.splitlines()
    assert 'DIFF  0 9 * * 1-6  2 different readings' in lines
    assert ('     same for the first 5 runs; first differs on Sun 2026-12-06: '
            'A has nothing, this has Sun 2026-12-06 09:00') in lines
    # The first runs are still listed, for both groups.
    assert lines.count('     Tue 2026-12-01 09:00, Wed 2026-12-02 09:00, Thu 2026-12-03 09:00, ...') == 2
    report = json.loads(cli(*args, '--json').stdout)
    assert report['summary'] == {'expressions': 1, 'differ': 1, 'exit_code': 1}
    row, = report['expressions']
    assert row['status'] == 'differ'
    assert [note['code'] for note in row['notes']] == ['numeric_weekday']
    assert row['groups'][1]['libraries'] == ['apscheduler']
    assert row['groups'][1]['kind'] == 'different_times'
    assert [len(group['runs']) for group in row['groups']] == [5, 5]
    assert row['later_diff'] == {
        'same_runs': 5, 'date': '2026-12-06',
        'groups': [{'label': 'B', 'date': '2026-12-06', 'a': None, 'x': '2026-12-06T09:00:00+00:00'}],
        'not_compared': []}


@pytest.mark.parametrize('day', range(1, 8))
def test_result_does_not_depend_on_the_day_or_the_way_it_is_asked(tmp_path, day):
    start = ('--from', f'2026-12-0{day}T00:00:00Z')
    listed, crontab = tmp_path / 'list.txt', tmp_path / 'crontab'
    listed.write_text(f'{OFFICE_HOURS}\n', encoding='utf-8')
    crontab.write_text(f'{OFFICE_HOURS} /x\n', encoding='utf-8')
    later = []
    for source in ((OFFICE_HOURS,), ('--file', str(listed)), ('--crontab', str(crontab))):
        text = cli(*source, *start)
        assert text.returncode == 1
        assert f'DIFF  {OFFICE_HOURS}  2 different readings' in text.stdout
        result = cli(*source, *start, '--json')
        assert result.returncode == 1
        row, = json.loads(result.stdout)['expressions']
        assert row['status'] == 'differ'
        assert row['groups'][1]['libraries'] == ['apscheduler']
        later.append(row.get('later_diff'))
    assert later[0] == later[1] == later[2]
    # From the weekend on, the first five runs already differ.
    assert (later[0] or {}).get('date') == ('2026-12-05' if day < 5 else None)


@pytest.mark.parametrize('count', [1, 20])
def test_any_count_finds_it(count):
    result = cli(OFFICE_HOURS, '--from', '2026-12-01T00:00:00Z', '--count', str(count))
    assert result.returncode == 1
    same = 'first run' if count == 1 else 'first 20 runs'
    assert f'same for the {same}; first differs on Sat 2026-12-05: ' in result.stdout


def test_schedules_that_agree_stay_same():
    expressions = ['0 9 * * MON-FRI', '0 3 * * *', '*/15 * * * *', '0 3 1 * *', '0 0 * * *', 'not a schedule']
    result = cli(*expressions, '--from', '2026-12-01T00:00:00Z')
    assert result.returncode == 0
    assert [line for line in result.stdout.splitlines() if line.startswith(('SAME', 'DIFF'))] == [
        f'SAME  {expr}' for expr in expressions]
    report = json.loads(cli(*expressions, '--from', '2026-12-01T00:00:00Z', '--json').stdout)
    assert all(set(row) == {'expr', 'status', 'notes', 'groups'} for row in report['expressions'])


def test_one_library_is_still_inconclusive():
    result = cli('0 9 * * 1-6', '--from', '2026-12-01T00:00:00Z', '--libs', 'apscheduler')
    assert result.returncode == 2
    assert 'INCONCLUSIVE  0 9 * * 1-6' in result.stdout.splitlines()


def test_each_crontab_line_uses_its_own_time_zone(tmp_path):
    path = tmp_path / 'crontab'
    path.write_text('30 2 * * * /x\nCRON_TZ=America/New_York\n30 2 * * * /y\n', encoding='utf-8')
    result = cli('--crontab', str(path), '--from', '2027-02-20T00:00:00Z', '--libs', 'croniter,celery', '--json')
    assert result.returncode == 1
    utc, new_york = json.loads(result.stdout)['expressions']
    assert utc['status'] == 'same' and 'later_diff' not in utc
    assert new_york['groups'][1]['kind'] == 'dst'
    assert new_york['later_diff']['groups'] == [
        {'label': 'B', 'date': '2027-03-14', 'a': '2027-03-14T03:00:00-04:00', 'x': '2027-03-14T03:30:00-04:00'}]


def run_main(capsys, *args):
    code = cli_module.main([*args, '--from', '2026-12-01T00:00:00Z'])
    return code, capsys.readouterr().out


@pytest.mark.parametrize('failing, code, dropped', [
    ('celery', 1, ['celery']),
    ('apscheduler', 0, None),  # the only one that differs
])
def test_library_that_fails_later_is_left_out(monkeypatch, capsys, failing, code, dropped):
    original = libs._python_search

    def search_that_breaks(name, *args):
        search = original(name, *args)

        def broken(moment):
            if moment > dt('2026-12-05T12:00:00+00:00'):
                raise RuntimeError('stuck')
            return search(moment)
        return broken if name == failing else search

    args = ('0 9 * * 1-6', '--count', '3', '--libs', ','.join(PYTHON_LIBS), '--json')
    monkeypatch.setattr(libs, '_python_search', search_that_breaks)
    result, out = run_main(capsys, *args)
    assert result == code
    row, = json.loads(out)['expressions']
    assert (row.get('later_diff') or {}).get('not_compared') == dropped
    if dropped is None:
        assert row['groups'][0]['libraries'] == list(PYTHON_LIBS)
        # Still SAME, but the report says which library was not checked to the end.
        assert (row['status'], row['not_compared']) == ('same', ['apscheduler'])
        result, out = run_main(capsys, *args[:-1])
        assert result == 0
        assert '  not compared after the first 3 runs: apscheduler' in out.splitlines()
    else:
        assert 'not_compared' not in row


def test_first_result_stands_when_fewer_than_two_can_be_asked(monkeypatch, capsys):
    args = ('0 9 * * 1-6', '--libs', ','.join(PYTHON_LIBS))
    original = libs._first_run_of_each_day
    calls = []

    def only_the_first(search, start, starts):
        calls.append(start)
        if len(calls) > 1:
            raise TimeoutError
        return original(search, start, starts)

    monkeypatch.setattr(libs, '_first_run_of_each_day', only_the_first)
    code, out = run_main(capsys, *args)
    assert (code, len(calls)) == (0, 3)
    assert 'SAME  0 9 * * 1-6' in out.splitlines()
    assert '  not compared after the first 5 runs: apscheduler, celery' in out.splitlines()


def test_node_timeout_in_the_later_search_only_drops_the_node_libraries(monkeypatch, capsys):
    original = subprocess.run
    timeouts = []

    def run(command, **options):
        if 'dayStarts' in (options.get('input') or ''):
            timeouts.append(options['timeout'])
            raise subprocess.TimeoutExpired(command, options['timeout'])
        return original(command, **options)

    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(subprocess, 'run', run)
    code, out = run_main(capsys, '0 9 * * MON-FRI', '0 9 * * 1-6', '--json')
    report = json.loads(out)
    node = [lib['name'] for lib in report['libraries'] if lib['name'] in libs.NODE_LIBRARIES and lib['status'] == 'ok']
    if not node:
        skip_or_fail('the Node libraries are not installed')
    assert code == 1
    assert timeouts == [30]  # one process for both expressions
    weekdays, saturday = report['expressions']
    assert weekdays['status'] == 'same' and 'later_diff' not in weekdays
    assert weekdays['not_compared'] == node
    assert saturday['later_diff']['not_compared'] == node
    assert [group['libraries'] for group in saturday['groups']] == [['croniter', 'celery'], ['apscheduler']]


def test_search_that_does_not_move_forward_ends():
    start = dt('2026-12-01T00:00:00+00:00')
    with pytest.raises(RuntimeError):
        libs._first_run_of_each_day(lambda moment: start + timedelta(hours=1), start, libs.day_starts(start, 'UTC'))


def test_library_that_stops_early_does_not_cause_a_difference():
    # croner has no runs after the year 2999, and cron-parser gets stuck when Lord Howe turns back 30 minutes.
    for args in (('0 0 * * *', '--from', '2999-12-10T00:00:00Z'),
                 ('0 6 * * SUN', '--from', '2027-03-13T00:00:00', '--tz', 'Australia/Lord_Howe', '--count', '2')):
        result = cli(*args)
        assert (result.returncode, result.stdout.count('SAME')) == (0, 1), result.stdout


def test_command_and_crontab_report_what_was_not_compared(monkeypatch, capsys, tmp_path):
    path = tmp_path / 'crontab'
    path.write_text('0 9 * * * /x\n', encoding='utf-8')
    original = libs.run_days
    monkeypatch.setattr(cli_module, 'run_days', lambda *args: [
        {name: runs for name, runs in days.items() if name != 'celery'} for days in original(*args)])
    for source in (('0 9 * * *',), ('--crontab', str(path))):
        code, out = run_main(capsys, *source, '--count', '1', '--libs', ','.join(PYTHON_LIBS))
        assert code == 0
        assert out.count('  not compared after the first run: celery\n') == 1
        code, out = run_main(capsys, *source, '--libs', ','.join(PYTHON_LIBS), '--json')
        assert (code, json.loads(out)['expressions'][0]['not_compared']) == (0, ['celery'])


def test_cron_that_gives_up_early_is_left_out(tmp_path):
    # A stand-in for npm cron that finds a daily run until December 4, then gives up with cron's own message.
    if not shutil.which('node'):
        skip_or_fail('node is not installed')
    package = tmp_path / 'node_modules' / 'cron'
    package.mkdir(parents=True)
    (package / 'package.json').write_text('{"name": "cron", "version": "4.4.2", "main": "index.js"}', encoding='utf-8')
    (package / 'index.js').write_text('''
exports.CronTime = class {
  getNextDateFrom(after) {
    const next = new Date(after);
    next.setUTCHours(9, 0, 0, 0);
    if (next <= after) next.setUTCDate(next.getUTCDate() + 1);
    if (next > new Date('2026-12-05T00:00:00Z')) {
      throw new Error('Something went wrong. No execution date was found in the next 8 years.');
    }
    return {toJSDate: () => next};
  }
};
''', encoding='utf-8')

    def run(expr, libraries):
        result = subprocess.run([sys.executable, '-m', 'cron_twinread.cli', expr, '--from', '2026-12-01T00:00:00Z',
                                 '--count', '3', '--libs', libraries, '--json'],
                                cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False)
        report = json.loads(result.stdout)
        assert [lib['status'] for lib in report['libraries'] if lib['name'] == 'cron'] == ['ok']
        return result.returncode, report['expressions'][0]

    for libraries in ('croniter,cron', 'croniter,celery,cron'):
        code, row = run('0 9 * * *', libraries)
        assert (code, row['status'], 'later_diff' in row) == (0, 'same', False)
        assert row['not_compared'] == ['cron']
    # The others still differ from each other.
    code, row = run('0 9 * * 1-6', 'croniter,apscheduler,cron')
    assert (code, row['later_diff']['not_compared']) == (1, ['cron'])


def test_last_supported_year():
    result = cli('0 3 * * *', '0 9 * * SAT', '--from', '9993-12-31T23:59:00Z', '--libs', ','.join(PYTHON_LIBS))
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize('tz, start, dates, hours', [
    # Hours in the days that are not 24 hours long.
    ('America/New_York', '2027-02-20T12:00:00-05:00', 35, {'2027-03-14': 23}),
    ('America/New_York', '2026-10-10T12:00:00-04:00', 35, {'2026-11-01': 25}),
    ('Australia/Lord_Howe', '2027-03-10T12:00:00+11:00', 35, {'2027-04-04': 24.5}),
    ('Australia/Lord_Howe', '2026-09-10T12:00:00+10:30', 35, {'2026-10-04': 23.5}),
    ('Asia/Taipei', '2026-12-01T12:00:00+08:00', 35, {}),
    ('UTC', '2026-12-01T12:00:00+00:00', 35, {}),
    # Midnight does not exist, and a whole date does not exist.
    ('America/Santiago', '2026-08-20T12:00:00-04:00', 35, {'2026-09-06': 23}),
    ('Pacific/Apia', '2011-12-10T12:00:00-10:00', 34, {}),
])
def test_dates_start_at_the_real_local_midnight(tz, start, dates, hours):
    zone = ZoneInfo(tz)
    start = dt(start)
    starts = libs.day_starts(start, tz)
    assert len(starts) == 36
    days = sorted(set(starts))
    found = {}
    for begin, end in zip(days, days[1:]):
        date = begin.astimezone(zone).date()
        assert (begin - timedelta(seconds=1)).astimezone(zone).date() < date
        assert (end - timedelta(seconds=1)).astimezone(zone).date() == date
        found[date.isoformat()] = (end - begin).total_seconds() / 3600
    assert len(found) == dates
    assert {date: length for date, length in found.items() if length != 24} == hours


@pytest.mark.parametrize('tz, start', [
    ('America/New_York', '2027-02-20T12:00:00-05:00'), ('America/New_York', '2026-10-10T12:00:00-04:00'),
    ('Australia/Lord_Howe', '2026-09-10T12:00:00+10:30'), ('Asia/Taipei', '2026-12-01T12:00:00+08:00'),
    ('UTC', '2026-12-01T12:00:00+00:00'),
])
@pytest.mark.parametrize('expr', ['*/20 * * * *', '15 5 * * *'])
def test_every_library_gives_the_first_run_of_each_date(expr, tz, start):
    zone = ZoneInfo(tz)
    start = dt(start)
    found, = libs.run_days([expr], start, tz, libs.LIBRARIES, ROOT)
    assert set(found) >= set(PYTHON_LIBS)
    if len(found) < len(libs.LIBRARIES):
        skip_or_fail(f'not installed: {set(libs.LIBRARIES) - set(found)}')
    first = start.astimezone(zone).date()
    for name, runs in found.items():
        local = [run.astimezone(zone) for run in runs]
        dates = [run.date() for run in local]
        assert len(dates) == len(set(dates)), name
        later = [first + timedelta(days=number) for number in range(1, 36)]
        if expr.startswith('15'):
            assert dates == later, name
            assert {(run.hour, run.minute) for run in local} == {(5, 15)}, name
        else:
            assert dates == [first, *later], name
            assert {(run.hour, run.minute) for run in local[1:]} == {(0, 0)}, name


def test_groups_and_dates_of_several_later_differences():
    start = dt('2026-12-01T00:00:00+00:00')
    first = [dt('2026-12-01T09:00:00+00:00')]
    result = compare_expression('0 9 * * *', {name: {'status': 'ok', 'runs': first} for name in libs.LIBRARIES}, start, 'UTC')

    def days(*numbers):
        return [datetime(2026, 12, number, 9, tzinfo=timezone.utc) for number in numbers]

    everyone = {name: days(1, 2, 3, 4) for name in libs.LIBRARIES}
    assert compare_later(result, everyone, start, 'UTC') is result
    assert compare_later(result, {'celery': days(1)}, start, 'UTC') == {
        **result, 'not_compared': [name for name in libs.LIBRARIES if name != 'celery']}
    assert compare_later(result, {}, start, 'UTC') == {**result, 'not_compared': list(libs.LIBRARIES)}
    later = compare_later(result, {**everyone, 'croniter': days(1, 2, 3), 'celery': days(1, 2, 3, 4, 5),
                                   'cron': days(1, 3, 4, 6)}, start, 'UTC')
    assert [(group['libraries'], group['kind']) for group in later['groups']] == [
        (['apscheduler', 'cron-parser', 'croner'], None), (['croniter'], 'fewer_runs'),
        (['celery'], 'more_runs'), (['cron'], 'different_times')]
    assert later['later_diff']['date'] == '2026-12-02'
    assert [(entry['label'], entry['date']) for entry in later['later_diff']['groups']] == [
        ('B', '2026-12-04'), ('C', '2026-12-05'), ('D', '2026-12-02')]
