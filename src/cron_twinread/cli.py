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
from .compare import compare_expression, compare_later, needs_later_check
from .crontab import is_system_path, parse_crontab, read_crontab
from .libs import LIBRARIES, NOT_INSTALLED, day_starts, install_js, run_days, run_libraries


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


def _load_zone(name):
    """The time zone, or None unless both Python and Node know it."""
    try:
        zone = ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):  # OSError: a directory such as "America"
        return None
    if name not in available_timezones() or name in ('Factory', 'localtime') or not _node_accepts_zone(name):
        return None
    return zone


def _load_crontab(path, system, parser):
    try:
        crontab = parse_crontab(read_crontab(path), system)
    except (OSError, ValueError) as exc:
        parser.value_error(f'cannot read --crontab {path}: {exc}')
    for name, line in crontab['zones'].items():
        if _load_zone(name) is None:
            # "CRON_TZ=UTC 0 3 * * * command" is one setting to cron. Do not print the command.
            shown = name if re.fullmatch(r'[\w+/.-]+', name) else 'the value is not a time zone name'
            parser.value_error(f'--crontab line {line}: unknown time zone in CRON_TZ: {shown}')
    return crontab


def _skipped_text(skipped):
    labels = {'blank': 'blank', 'comment': 'comment', 'environment': 'environment', 'reboot': '@reboot'}
    count = sum(skipped.values())
    details = ', '.join(f'{skipped[key]} {label}' for key, label in labels.items() if skipped[key])
    return f"skipped {count} line{'' if count == 1 else 's'}" + (f' ({details})' if details else '')


def _report_crontab_problems(crontab, path, system, parser):
    """Print what is wrong with the file to stderr; exit if it has nothing to compare."""
    if not system and (crontab['unmarked_system_line'] or is_system_path(path)):
        where = f"line {crontab['unmarked_system_line']}" if crontab['unmarked_system_line'] else 'this file'
        print(f'{parser.prog}: warning: {where} looks like the /etc/crontab format, with a user name before '
              'the command; if it is, add --system', file=sys.stderr)
    for problem in crontab['malformed']:
        print(f"{parser.prog}: error: --crontab line {problem['line']}: {problem['reason']}", file=sys.stderr)
    if not crontab['entries']:
        parser.value_error(f"no schedule to compare in --crontab {path}: {_skipped_text(crontab['skipped'])}, "
                           f"{len(crontab['malformed'])} malformed")


def _run_crontab(entries, start, tz, count, selected):
    """Like run_libraries, but each entry is read in its own time zone."""
    merged = {}
    for zone in dict.fromkeys(entry['tz'] or tz for entry in entries):
        indexes = [i for i, entry in enumerate(entries) if (entry['tz'] or tz) == zone]
        results = run_libraries([entries[i]['expr'] for i in indexes], start, zone, count, selected)
        for name, result in results.items():
            library = merged.setdefault(name, {**result, 'results': [None] * len(entries)})
            if library['status'] == 'skipped':
                continue
            if result['status'] == 'skipped':  # in one zone only, such as a Node timeout
                merged[name] = result
                continue
            for index, reading in zip(indexes, result['results']):
                library['results'][index] = reading
    return merged


def _check_later_days(expressions, start, tz, selected):
    """Compare the expressions that look the same again, with the first run of each of the next days."""
    for zone in dict.fromkeys(row.get('tz', tz) for row in expressions):
        end = day_starts(start, zone)[-1]
        indexes = [i for i, row in enumerate(expressions) if row.get('tz', tz) == zone and needs_later_check(row, end)]
        if not indexes:
            continue
        found = run_days([expressions[i]['expr'] for i in indexes], start, zone, selected)
        for index, days in zip(indexes, found):
            expressions[index] = compare_later(expressions[index], days, start, zone)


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


def _first_runs(count):
    return f'first {count} runs' if count > 1 else 'first run'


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
        tz, prefix, shown = report['tz'], '', expression['expr']
        if 'line' in expression:
            tz, prefix = expression['tz'], f"line {expression['line']}: "
            if expression['source'].startswith('@'):
                shown = f"{expression['source']} ({shown})"
            if tz != report['tz']:
                shown += f'  CRON_TZ={tz}'
        if expression['status'] == 'same':
            lines.append(f"{prefix}{'SAME' if comparable else 'INCONCLUSIVE'}  {shown}")
            group = expression['groups'][0] if expression['groups'] else None
            if group:
                if group['runs'] is None:
                    for name, error in group['errors'].items():
                        lines.append(f'     {name}: {error}')
                else:
                    lines.append('     ' + _preview(group['runs'], tz))
            if expression.get('not_compared'):
                lines.append(f"  not compared after the {_first_runs(len(group['runs']))}: "
                             f"{', '.join(expression['not_compared'])}")
        else:
            lines.append(f"{prefix}DIFF  {shown}  {len(expression['groups'])} different readings")
            later = expression.get('later_diff')
            if later:
                same = _first_runs(later['same_runs'])
                first_days = {entry['label']: entry for entry in later['groups']}
            for group in expression['groups']:
                suffix = f"  -- {group['kind_text']}" if group['kind_text'] else ''
                lines.append(f"  {group['label']}  {', '.join(group['libraries'])}{suffix}")
                if group['runs'] is None:
                    for name, error in group['errors'].items():
                        lines.append(f'     {name}: {error}')
                else:
                    lines.append('     ' + _preview(group['runs'], tz))
                    first = group['first_diff']
                    if first:
                        lines.append(f"     first differs at run {first['index'] + 1}: A has {_time(first['a'], tz)}, this has {_time(first['x'], tz)}")
                    if later and group['label'] in first_days:
                        entry = first_days[group['label']]
                        date = datetime.fromisoformat(entry['date']).strftime('%a %Y-%m-%d')
                        lines.append(f"     same for the {same}; first differs on {date}: "
                                     f"A has {_time(entry['a'], tz)}, this has {_time(entry['x'], tz)}")
            if later and later['not_compared']:
                lines.append(f"  not compared after the {same}: {', '.join(later['not_compared'])}")
            for note in expression['notes']:
                lines.append('  note: ' + note['text'])
        if 'command' in expression:
            if 'user' in expression:
                lines.append(f"  user: {expression['user']}")
            lines.append(f"  command: {expression['command']}")
    lines.append('')
    count = report['summary']['differ']
    lines.append(f"{count} of {report['summary']['expressions']} expressions read differently.")
    if 'crontab' in report:
        crontab, schedules = report['crontab'], report['summary']['schedules']
        lines.append(f"Read {schedules} schedule{'' if schedules == 1 else 's'}; {_skipped_text(crontab['skipped'])}.")
        if crontab['reboot_lines']:
            lines.append(f"@reboot has no fixed time, so it is not compared: line {', '.join(map(str, crontab['reboot_lines']))}.")
        if crontab['malformed']:
            lines.append(f"Malformed and not compared: line {', '.join(str(p['line']) for p in crontab['malformed'])}.")
    if not comparable:
        lines.append('Fewer than two libraries available; comparison inconclusive.')
    return '\n'.join(lines)


def main(argv=None):
    parser = Parser(
        prog='cron-twinread',
        usage='%(prog)s [EXPR ...] [--file PATH] [--from ISO8601] [--tz NAME] [--count N] '
              '[--libs LIST] [--json] [--install-js] [--version]\n       %(prog)s --install-js\n'
              '       %(prog)s --crontab PATH [--system] [--show-commands] [OPTION ...]',
        description='Compare the next runs of cron expressions across scheduler libraries.',
    )
    parser.add_argument('expressions', nargs='*', metavar='EXPR',
                        help='Compare at least one cron expression from arguments and/or --file, unless using --install-js alone.')
    parser.add_argument('--file', metavar='PATH',
                        help='Read one expression per nonblank line; use - for stdin. Appended after EXPR arguments.')
    parser.add_argument('--crontab', metavar='PATH',
                        help='Read the schedules of a crontab file and report them by line number; use - for stdin. '
                             'CRON_TZ= sets the time zone of the lines below it. TZ= only affects commands, '
                             'so it is ignored. Cannot be combined with EXPR or --file.')
    parser.add_argument('--system', action='store_true',
                        help='The --crontab file is in the /etc/crontab format: a user name comes before the command.')
    parser.add_argument('--show-commands', action='store_true',
                        help='Include the commands of the --crontab file in the report. They can contain passwords.')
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
    crontab = None
    if args.crontab is not None:
        if args.expressions or args.file is not None:
            parser.error('--crontab cannot be combined with EXPR or --file')
    elif args.system or args.show_commands:
        parser.error('--system and --show-commands need --crontab')
    if args.file is not None:
        args.expressions.extend(_file_expressions(args.file, parser))
    if not args.expressions and args.crontab is None and not args.install_js:
        parser.error('at least one expression is required')
    if not 1 <= args.count <= 20:
        parser.value_error('--count must be between 1 and 20')
    zone = _load_zone(args.tz)
    if zone is None:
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
    if args.crontab is not None:
        crontab = _load_crontab(args.crontab, args.system, parser)
        _report_crontab_problems(crontab, args.crontab, args.system, parser)
        args.expressions = [entry['expr'] for entry in crontab['entries']]
    if args.install_js:
        if not install_js():
            return 3
        if not args.expressions:
            return 0
    if crontab is None:
        results = run_libraries(args.expressions, start, args.tz, args.count, selected)
    else:
        results = _run_crontab(crontab['entries'], start, args.tz, args.count, selected)
    libraries = [{'name': name, 'status': entry['status'], 'version': entry.get('version'),
                  'reason': entry.get('reason')} for name, entry in results.items()]
    expressions = []
    for index, expr in enumerate(args.expressions):
        readings = {name: entry['results'][index] for name, entry in results.items() if entry['status'] == 'ok'}
        if crontab is None:
            expressions.append(compare_expression(expr, readings, start, args.tz))
            continue
        entry = crontab['entries'][index]
        tz = entry['tz'] or args.tz
        row = {'line': entry['line'], 'source': entry['source'], 'tz': tz,
               **compare_expression(expr, readings, start, tz)}
        if args.show_commands:
            row.update({'user': entry['user']} if args.system else {}, command=entry['command'])
        expressions.append(row)
    _check_later_days(expressions, start, args.tz, [lib['name'] for lib in libraries if lib['status'] == 'ok'])
    available = sum(entry['status'] == 'ok' for entry in results.values())
    differ = sum(e['status'] == 'differ' for e in expressions)
    exit_code = 2 if available < 2 else 1 if differ else 0
    summary = {'expressions': len(expressions), 'differ': differ, 'exit_code': exit_code}
    if crontab is not None:
        if crontab['malformed']:
            exit_code = summary['exit_code'] = 3
        summary.update(schedules=len(expressions), skipped_lines=sum(crontab['skipped'].values()),
                       malformed_lines=len(crontab['malformed']))
    report = {'tool': 'cron-twinread', 'version': __version__, 'from': start.astimezone(zone).isoformat(),
              'tz': args.tz, 'count': args.count, 'libraries': libraries, 'expressions': expressions, 'summary': summary}
    if crontab is not None:
        report['crontab'] = {key: crontab[key] for key in ('skipped', 'reboot_lines', 'malformed')}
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
