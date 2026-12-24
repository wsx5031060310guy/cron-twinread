"""Adapters for the six schedulers."""
import json
import math
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from importlib.metadata import version
from pathlib import Path
from zoneinfo import ZoneInfo

LIBRARIES = ('croniter', 'apscheduler', 'celery', 'cron-parser', 'croner', 'cron')
NODE_LIBRARIES = LIBRARIES[3:]
NOT_INSTALLED = 'not installed (run cron-twinread --install-js, or run from a project that has it)'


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


def _python_read(name, expr, start, tz, count):
    zone = ZoneInfo(tz)
    local = start.astimezone(zone)
    limit = _limit(start)
    runs = []
    if name == 'croniter':
        from croniter import croniter
        iterator = croniter(expr, local)
        for _ in range(count):
            try:
                value = _next_utc(iterator.get_next(datetime))
            except (StopIteration, OverflowError):
                break
            if value > limit:
                break
            runs.append(value)
    elif name == 'apscheduler':
        from apscheduler.triggers.cron import CronTrigger
        schedule = CronTrigger.from_crontab(expr, timezone=zone)
        now = (start.astimezone(timezone.utc) + timedelta(microseconds=1)).astimezone(zone)
        for _ in range(count):
            value = schedule.get_next_fire_time(None, now)
            if value is None or _next_utc(value) > limit:
                break
            utc_value = _next_utc(value)
            runs.append(utc_value)
            now = (utc_value + timedelta(microseconds=1)).astimezone(zone)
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
        last = start.astimezone(timezone.utc)
        for _ in range(count):
            clock[0] = last
            estimate = schedule.remaining_estimate(last.astimezone(zone))
            # Celery's estimate can cross a DST transition in wall time.
            # Recheck a two-day window with beat's own is_due predicate.
            vicinity = last + estimate - timedelta(days=2)
            cursor = max(last, vicinity).replace(second=0, microsecond=0)
            found = None
            while True:
                cursor += timedelta(minutes=1)
                if cursor > limit:
                    break
                clock[0] = cursor
                if schedule.is_due(last.astimezone(zone))[0]:
                    found = cursor
                    break
            if found is None:
                break
            runs.append(found)
            last = found
    return runs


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
        node = shutil.which('node')
        reason = None
        if not node:
            reason = 'node not found'
        else:
            # Round down: int() rounds up before 1970, which can land on the next run and skip it.
            payload = {'expressions': expressions, 'start': math.floor(start.timestamp() * 1000),
                       'tz': tz, 'count': count, 'libraries': node_names,
                       'searchPaths': [str(search_path or Path.cwd()), str(cache_dir())]}
            try:
                proc = subprocess.run([node, str(Path(__file__).with_name('js_runner.js'))],
                                      input=json.dumps(payload), text=True, capture_output=True,
                                      timeout=30, check=True)
                data = json.loads(proc.stdout)
            except subprocess.TimeoutExpired:
                reason = 'node timed out'
            except (OSError, subprocess.CalledProcessError, ValueError) as exc:
                reason = _error(exc)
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
                            readings.append({'status': 'ok', 'runs': [datetime.fromtimestamp(ms / 1000, timezone.utc) for ms in item['runs']]})
                    results[name] = {'status': 'ok', 'version': entry['version'], 'reason': None, 'results': readings}
    return {name: results[name] for name in LIBRARIES if name in results}
