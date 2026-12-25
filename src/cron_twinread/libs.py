"""Adapters for the six schedulers."""
import json
import math
import os
import shutil
import subprocess
import sys
from bisect import bisect_right
from datetime import datetime, time, timedelta, timezone
from importlib.metadata import version
from pathlib import Path
from zoneinfo import ZoneInfo

LIBRARIES = ('croniter', 'apscheduler', 'celery', 'cron-parser', 'croner', 'cron')
NODE_LIBRARIES = LIBRARIES[3:]
NOT_INSTALLED = 'not installed (run cron-twinread --install-js, or run from a project that has it)'
# How many days after the start to compare the first run of each day. Covers every weekday and a month end.
LATER_DAYS = 35


def cache_dir():
    return Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'cron-twinread' / 'node'


def install_js():
    directory = cache_dir()
    command = ['npm', 'install', '--prefix', str(directory), '--ignore-scripts', '--no-audit', '--no-fund',
               'cron-parser@5.10.7', 'croner@11.1.0', 'cron@4.4.2']
    # stderr only: stdout may carry the --json report.
    print(' '.join(command), file=sys.stderr)
    if not shutil.which('npm'):
        print('cron-twinread: error: --install-js failed: npm not found', file=sys.stderr)
        return False
    try:
        result = subprocess.run(command, stdout=sys.stderr, timeout=120, check=False)
        if result.returncode:
            print(f'cron-twinread: error: --install-js failed: npm exited with status {result.returncode}',
                  file=sys.stderr)
            return False
        return True
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f'cron-twinread: error: --install-js failed: {_error(exc)}', file=sys.stderr)
        return False


def _error(exc):
    return str(exc).splitlines()[0][:200] if str(exc).splitlines() else type(exc).__name__


def _next_utc(value):
    return value.astimezone(timezone.utc)


def _limit(start):
    utc = start.astimezone(timezone.utc)
    try:
        return utc.replace(year=utc.year + 5)
    except ValueError:  # February 29 in a non-leap year
        return utc.replace(year=utc.year + 5, day=28)


def _celery_next(schedule, clock, last, limit, zone):
    """The first whole minute after last when beat would call the schedule due, or None after limit."""
    clock[0] = last
    estimate = schedule.remaining_estimate(last.astimezone(zone))

    def reached(moment):
        clock[0] = moment
        return schedule.remaining_estimate(last.astimezone(zone)) <= timedelta(0)

    # Celery's estimate can cross a DST transition in wall time.
    # Recheck a two-day window with beat's own is_due predicate.
    cursor = max(last, last + estimate - timedelta(days=2)).replace(second=0, microsecond=0)
    if cursor > limit:
        return None
    # Celery compares wall time, so while the UTC offset stays the same the run is only reached
    # once: halve the window first instead of asking about every minute.
    minutes = 4 * 24 * 60
    offsets = {(cursor + timedelta(hours=hours)).astimezone(zone).utcoffset() for hours in range(97)}
    if len(offsets) == 1 and reached(cursor + timedelta(minutes=minutes)):
        low, high = 0, minutes
        while high - low > 1:
            middle = (low + high) // 2
            if reached(cursor + timedelta(minutes=middle)):
                high = middle
            else:
                low = middle
        cursor += timedelta(minutes=low)
    while True:
        cursor += timedelta(minutes=1)
        if cursor > limit:
            return None
        clock[0] = cursor
        if schedule.is_due(last.astimezone(zone))[0]:
            return cursor


def _python_search(name, expr, start, tz, limit):
    """A function that takes an instant and returns the library's next run after it, or None if there is none."""
    zone = ZoneInfo(tz)
    if name == 'croniter':
        from croniter import croniter
        iterator = croniter(expr, start.astimezone(zone))
        position = start

        def search(moment):
            nonlocal position
            if moment != position:
                iterator.set_current(moment.astimezone(zone), force=True)
            position = _next_utc(iterator.get_next(datetime))
            return position
    elif name == 'apscheduler':
        from apscheduler.triggers.cron import CronTrigger
        schedule = CronTrigger.from_crontab(expr, timezone=zone)

        def search(moment):
            now = (moment.astimezone(timezone.utc) + timedelta(microseconds=1)).astimezone(zone)
            value = schedule.get_next_fire_time(None, now)
            return None if value is None else _next_utc(value)
    else:
        if len(expr.split()) != 5:
            raise ValueError('celery crontab takes exactly 5 fields')
        from celery import Celery
        from celery.schedules import crontab
        fields = expr.split()
        app = Celery(set_as_current=False)
        app.conf.timezone = tz
        app.conf.enable_utc = True
        clock = [start.astimezone(timezone.utc)]
        schedule = crontab(minute=fields[0], hour=fields[1], day_of_month=fields[2],
                           month_of_year=fields[3], day_of_week=fields[4], app=app,
                           nowfun=lambda: clock[0].astimezone(zone))

        def search(moment):
            return _celery_next(schedule, clock, moment.astimezone(timezone.utc), limit, zone)
    return search


def _python_read(name, expr, start, tz, count):
    limit = _limit(start)
    search = _python_search(name, expr, start, tz, limit)
    runs = []
    value = start
    for _ in range(count):
        try:
            value = search(value)
        except (StopIteration, OverflowError):
            if name != 'croniter':
                raise
            break
        if value is None or value > limit:
            break
        runs.append(value)
    return runs


def day_starts(start, tz, days=LATER_DAYS):
    """The UTC instants at which the local dates after start begin; the last one ends the search."""
    zone = ZoneInfo(tz)
    first = start.astimezone(zone).date()
    starts = []
    for number in range(1, days + 2):
        midnight = datetime.combine(first + timedelta(days=number), time())
        moment = midnight.replace(tzinfo=zone).astimezone(timezone.utc)
        if moment.astimezone(zone).replace(tzinfo=None) != midnight:
            # A DST change skips this midnight: find the first second that has the new date.
            low, high = moment - timedelta(days=2), moment
            while high - low > timedelta(seconds=1):
                middle = low + timedelta(seconds=(high - low) // timedelta(seconds=2))
                if middle.astimezone(zone).date() >= midnight.date():
                    high = middle
                else:
                    low = middle
            moment = high
        starts.append(moment)
    return starts


def _first_run_of_each_day(search, start, starts):
    """The first run on each local date until starts[-1]. Raises if the library stops moving forward."""
    runs = []
    value = search(start)
    while value is not None and value < starts[-1]:
        runs.append(value)
        tomorrow = starts[bisect_right(starts, value)]
        # Continue from the run itself, as a scheduler does. Only a day with more runs needs a jump to the next one.
        value = search(value)
        if value is not None and value < tomorrow:
            value = search(tomorrow - timedelta(seconds=1))
            if value is not None and value < tomorrow:
                raise RuntimeError('the search does not move forward')
    return runs


def _run_node(request, search_path):
    """What js_runner.js returns for the request, and the reason if it returns nothing."""
    node = shutil.which('node')
    if not node:
        return None, 'node not found'
    payload = {**request, 'searchPaths': [str(search_path or Path.cwd()), str(cache_dir())]}
    try:
        proc = subprocess.run([node, str(Path(__file__).with_name('js_runner.js'))],
                              input=json.dumps(payload), text=True, capture_output=True,
                              timeout=30, check=True)
        return json.loads(proc.stdout), None
    except subprocess.TimeoutExpired:
        return None, 'node timed out'
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        return None, _error(exc)


def _node_request(expressions, start, tz, names):
    # Round down: int() rounds up before 1970, which can land on the next run and skip it.
    return {'expressions': expressions, 'start': math.floor(start.timestamp() * 1000), 'tz': tz, 'libraries': names}


def _from_ms(values):
    return [datetime.fromtimestamp(ms / 1000, timezone.utc) for ms in values]


def run_days(expressions, start, tz, selected, search_path=None):
    """For each expression, {library: its first run on each local date, from start through LATER_DAYS days later}.

    A library that raises an error, times out or gets stuck is left out for that expression.
    """
    starts = day_starts(start, tz)
    found = [{} for _ in expressions]
    for name in selected:
        if name in NODE_LIBRARIES:
            continue
        for readings, expr in zip(found, expressions):
            try:
                readings[name] = _first_run_of_each_day(_python_search(name, expr, start, tz, starts[-1]), start, starts)
            except Exception:
                continue
    names = [name for name in selected if name in NODE_LIBRARIES]
    if names:
        request = {**_node_request(expressions, start, tz, names),
                   'dayStarts': [round(moment.timestamp() * 1000) for moment in starts]}
        data, _ = _run_node(request, search_path)
        for name in names:
            for readings, item in zip(found, (data or {}).get(name, {}).get('results', [])):
                if 'runs' in item:
                    readings[name] = _from_ms(item['runs'])
    return found


def run_libraries(expressions, start, tz, count, selected=None, search_path=None):
    selected = tuple(selected or LIBRARIES)
    results = {}
    for name in selected:
        if name in NODE_LIBRARIES:
            continue
        try:
            package = 'APScheduler' if name == 'apscheduler' else name
            library_version = version(package)
            __import__('apscheduler' if name == 'apscheduler' else name)
        except ImportError as exc:
            results[name] = {'status': 'skipped', 'reason': f'import failed: {_error(exc)}', 'version': None}
            continue
        readings = []
        for expr in expressions:
            try:
                readings.append({'status': 'ok', 'runs': _python_read(name, expr, start, tz, count)})
            except Exception as exc:
                readings.append({'status': 'rejects', 'error': _error(exc)})
        results[name] = {'status': 'ok', 'version': library_version, 'reason': None, 'results': readings}
    node_names = [name for name in selected if name in NODE_LIBRARIES]
    if node_names:
        data, reason = _run_node({**_node_request(expressions, start, tz, node_names), 'count': count}, search_path)
        for name in node_names:
            if reason:
                results[name] = {'status': 'skipped', 'version': None, 'reason': reason}
            else:
                entry = data[name]
                if entry['status'] == 'skipped':
                    results[name] = {'status': 'skipped', 'version': None, 'reason': entry['reason']}
                else:
                    readings = []
                    for item in entry['results']:
                        if 'error' in item:
                            readings.append({'status': 'rejects', 'error': item['error'][:200]})
                        else:
                            readings.append({'status': 'ok', 'runs': _from_ms(item['runs'])})
                    results[name] = {'status': 'ok', 'version': entry['version'], 'reason': None, 'results': readings}
    return {name: results[name] for name in LIBRARIES if name in results}
