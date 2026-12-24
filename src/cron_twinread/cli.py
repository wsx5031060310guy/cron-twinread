"""Command line interface for cron-twinread."""
import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from . import __version__
from .compare import compare_expression
from .libs import LIBRARIES, NOT_INSTALLED, install_js, run_libraries


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(3, f'{self.prog}: error: {message}\n')

    def value_error(self, message):
        self.exit(3, f'{self.prog}: error: {message}\n')


def _parse_start(value, zone, parser):
    if value is None:
        return datetime.now(timezone.utc).replace(second=0, microsecond=0)
    try:
        parsed = datetime.fromisoformat(value.strip().replace('Z', '+00:00').replace('z', '+00:00'))
        no_offset = parsed.tzinfo is None
        if no_offset:
            parsed = parsed.replace(tzinfo=zone)
        utc = parsed.astimezone(timezone.utc)
        # Leave room for the five-year search and library look-ahead.
        if not 2 <= utc.year <= 9993:
            raise ValueError('outside supported year range')
        local = utc.astimezone(zone)
        if no_offset and local.replace(tzinfo=None) != parsed.replace(tzinfo=None):
            parser.value_error(f'--from is a nonexistent local time in {zone.key} (DST gap)')
        return parsed
    except (ValueError, OverflowError, AttributeError):
        parser.value_error('invalid --from ISO8601 value or unsupported year (UTC 0002-9993)')


def _file_expressions(path, parser):
    try:
        content = sys.stdin.read() if path == '-' else Path(path).read_text(
            encoding='utf-8', errors='surrogateescape')
    except (OSError, UnicodeError, ValueError) as exc:
        parser.value_error(f'cannot read --file {path}: {exc}')
    content = content.removeprefix('\ufeff')  # byte order mark, not part of the first expression
    # Not splitlines(): it also splits at \f and \v, which separate fields.
    return [line.strip() for line in re.split(r'[\r\n]', content) if line.strip()]


def _node_accepts_zone(name):
    node = shutil.which('node')
    if node is None:
        return True
    script = ('try { new Intl.DateTimeFormat("en-US", {timeZone: process.argv[1]}); } '
              'catch (error) { process.exit(error instanceof RangeError ? 2 : 1); }')
    try:
        return subprocess.run([node, '-e', script, name], timeout=5, capture_output=True).returncode != 2
    except (OSError, subprocess.TimeoutExpired):
        return True  # run_libraries reports an unavailable Node runtime separately


def _time(value, tz):
    if value is None:
        return 'nothing'
    dt = datetime.fromisoformat(value)
    result = dt.strftime('%a %Y-%m-%d %H:%M')
    if dt.second:
        result += dt.strftime(':%S')
    if tz != 'UTC':
        offset = dt.strftime('%z')
        result += offset[:3] + ':' + offset[3:5]
        if len(offset) > 5:
            result += ':' + offset[5:7]
    return result


def _preview(runs, tz):
    if not runs:
        return '(no runs)'
    values = ', '.join(_time(run, tz) for run in runs[:3])
    return values + (', ...' if len(runs) > 3 else '')


def _render(report):
    lines = [f"cron-twinread {report['version']}  from {_time(report['from'], report['tz'])} {report['tz']}"
             f"  {report['count']} runs each"]
    libraries = report['libraries']
    lines.append('read by: ' + ', '.join(f"{lib['name']} {lib['version']}" for lib in libraries if lib['status'] == 'ok'))
    skipped = {}
    for lib in libraries:
        if lib['status'] == 'skipped':
            skipped.setdefault(lib['reason'], []).append(lib['name'])
    lines.append('skipped: ' + ('; '.join(
        f"{', '.join(names)} — " + ('not installed; run: cron-twinread --install-js'
                                  if reason == NOT_INSTALLED else reason)
        for reason, names in skipped.items()
    ) or 'none'))
    comparable = sum(lib['status'] == 'ok' for lib in libraries) >= 2
    for expression in report['expressions']:
        lines.append('')
        if expression['status'] == 'same':
            lines.append(f"{'SAME' if comparable else 'INCONCLUSIVE'}  {expression['expr']}")
            group = expression['groups'][0] if expression['groups'] else None
            if group:
                if group['runs'] is None:
                    for name, error in group['errors'].items():
                        lines.append(f'     {name}: {error}')
                else:
                    lines.append('     ' + _preview(group['runs'], report['tz']))
        else:
            lines.append(f"DIFF  {expression['expr']}  {len(expression['groups'])} different readings")
            for group in expression['groups']:
                suffix = f"  -- {group['kind_text']}" if group['kind_text'] else ''
                lines.append(f"  {group['label']}  {', '.join(group['libraries'])}{suffix}")
                if group['runs'] is None:
                    for name, error in group['errors'].items():
                        lines.append(f'     {name}: {error}')
                else:
                    lines.append('     ' + _preview(group['runs'], report['tz']))
                    first = group['first_diff']
                    if first:
                        lines.append(f"     first differs at run {first['index'] + 1}: A has {_time(first['a'], report['tz'])}, this has {_time(first['x'], report['tz'])}")
            for note in expression['notes']:
                lines.append('  note: ' + note['text'])
    lines.append('')
    count = report['summary']['differ']
    lines.append(f"{count} of {report['summary']['expressions']} expressions read differently.")
    if not comparable:
        lines.append('Fewer than two libraries available; comparison inconclusive.')
    return '\n'.join(lines)


def main(argv=None):
    parser = Parser(
        prog='cron-twinread',
        usage='%(prog)s [EXPR ...] [--file PATH] [--from ISO8601] [--tz NAME] [--count N] '
              '[--libs LIST] [--json] [--install-js] [--version]\n       %(prog)s --install-js',
        description='Compare the next runs of cron expressions across scheduler libraries.',
    )
    parser.add_argument('expressions', nargs='*', metavar='EXPR',
                        help='Compare at least one cron expression from arguments and/or --file, unless using --install-js alone.')
    parser.add_argument('--file', metavar='PATH',
                        help='Read one expression per nonblank line; use - for stdin. Appended after EXPR arguments.')
    parser.add_argument('--from', dest='start', metavar='ISO8601',
                        help='Start instant (default: now in UTC, rounded down to the minute); no offset uses --tz. '
                             'Supported UTC years: 0002-9993.')
    parser.add_argument('--tz', default='UTC', metavar='NAME',
                        help='IANA time zone for the schedule (default: UTC).')
    parser.add_argument('--count', type=int, default=5, metavar='N',
                        help='Runs per library, 1 to 20 (Default: 5).')
    parser.add_argument('--libs', metavar='LIST',
                        help='croniter,apscheduler,celery,cron-parser,croner,cron (comma-separated).')
    parser.add_argument('--json', action='store_true',
                        help='Machine-readable JSON report with runs, errors and differences.')
    parser.add_argument('--install-js', action='store_true',
                        help='Install pinned Node libraries into the cache using npm; may be used alone.')
    parser.add_argument('--version', action='version', version=f'%(prog)s {__version__}',
                        help='Show the version and exit.')
    args = parser.parse_args(argv)
    if args.file is not None:
        args.expressions.extend(_file_expressions(args.file, parser))
    if not args.expressions and not args.install_js:
        parser.error('at least one expression is required')
    if not 1 <= args.count <= 20:
        parser.value_error('--count must be between 1 and 20')
    try:
        zone = ZoneInfo(args.tz)
    except (ZoneInfoNotFoundError, ValueError):
        parser.value_error(f'unknown time zone: {args.tz}')
    if args.tz not in available_timezones() or args.tz in ('Factory', 'localtime') or not _node_accepts_zone(args.tz):
        parser.value_error(f'unknown time zone: {args.tz}')
    if args.libs is None:
        selected = LIBRARIES
    else:
        names = [name.strip() for name in args.libs.split(',')]
        if any(not name for name in names):
            parser.value_error('--libs is empty')
        unknown = next((name for name in names if name not in LIBRARIES), None)
        if unknown is not None:
            parser.value_error(f"unknown library in --libs: {unknown} (known: {', '.join(LIBRARIES)})")
        selected = tuple(dict.fromkeys(names))
    start = _parse_start(args.start, zone, parser)
    if args.install_js:
        if not install_js():
            return 3
        if not args.expressions:
            return 0
    results = run_libraries(args.expressions, start, args.tz, args.count, selected)
    libraries = [{'name': name, 'status': entry['status'], 'version': entry.get('version'),
                  'reason': entry.get('reason')} for name, entry in results.items()]
    expressions = []
    for index, expr in enumerate(args.expressions):
        readings = {name: entry['results'][index] for name, entry in results.items() if entry['status'] == 'ok'}
        expressions.append(compare_expression(expr, readings, start, args.tz))
    available = sum(entry['status'] == 'ok' for entry in results.values())
    differ = sum(e['status'] == 'differ' for e in expressions)
    exit_code = 2 if available < 2 else 1 if differ else 0
    summary = {'expressions': len(expressions), 'differ': differ, 'exit_code': exit_code}
    report = {'tool': 'cron-twinread', 'version': __version__, 'from': start.astimezone(zone).isoformat(),
              'tz': args.tz, 'count': args.count, 'libraries': libraries, 'expressions': expressions, 'summary': summary}
    if args.json:
        # Fewer than two readings compare nothing, so JSON lists no results (like date-twinread and email-twinread).
        output = json.dumps({**report, 'expressions': expressions if available >= 2 else []},
                            indent=2, ensure_ascii=False)
    else:
        output = _render(report)
    # argv can contain surrogateescaped filename bytes on Unix; never emit them as raw bytes.
    print(output.encode('utf-8', 'backslashreplace').decode('utf-8'))
    return exit_code


if __name__ == '__main__':
    sys.exit(main())
