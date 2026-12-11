"""Command line interface for cron-twinread."""
import argparse
import json
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import __version__
from .compare import compare_expression
from .libs import LIBRARIES, install_js, run_libraries


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(3, f'{self.prog}: error: {message}\n')


def _parse_start(value, zone, parser):
    if value is None:
        return datetime.now(timezone.utc).replace(second=0, microsecond=0)
    try:
        parsed = datetime.fromisoformat(value.strip().replace('Z', '+00:00').replace('z', '+00:00'))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=zone)
        return parsed
    except (ValueError, AttributeError):
        parser.error('invalid --from ISO8601 value')


def _time(value, tz):
    if value is None:
        return 'nothing'
    dt = datetime.fromisoformat(value)
    result = dt.strftime('%a %Y-%m-%d %H:%M')
    if dt.second:
        result += dt.strftime(':%S')
    if tz != 'UTC':
        result += dt.strftime('%z')[:3] + ':' + dt.strftime('%z')[3:]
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
    lines.append('skipped: ' + (', '.join(f"{lib['name']} ({lib['reason']})" for lib in libraries if lib['status'] == 'skipped') or 'none'))
    for expression in report['expressions']:
        lines.append('')
        if expression['status'] == 'same':
            lines.append(f"SAME  {expression['expr']}")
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
    return '\n'.join(lines)


def main(argv=None):
    parser = Parser(prog='cron-twinread')
    parser.add_argument('expressions', nargs='*', metavar='EXPR')
    parser.add_argument('--from', dest='start')
    parser.add_argument('--tz', default='UTC')
    parser.add_argument('--count', type=int, default=5)
    parser.add_argument('--libs')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--install-js', action='store_true')
    args = parser.parse_args(argv)
    if not args.expressions and not args.install_js:
        parser.error('at least one expression is required')
    if not 1 <= args.count <= 20:
        parser.error('--count must be between 1 and 20')
    try:
        zone = ZoneInfo(args.tz)
    except (ZoneInfoNotFoundError, ValueError):
        parser.error('unknown --tz time zone')
    selected = LIBRARIES if args.libs is None else tuple(dict.fromkeys(x.strip() for x in args.libs.split(',')))
    if not selected or any(name not in LIBRARIES for name in selected):
        parser.error('unknown --libs library')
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
    summary = {'expressions': len(expressions), 'differ': sum(e['status'] == 'differ' for e in expressions)}
    report = {'tool': 'cron-twinread', 'version': __version__, 'from': start.astimezone(zone).isoformat(),
              'tz': args.tz, 'count': args.count, 'libraries': libraries, 'expressions': expressions, 'summary': summary}
    print(json.dumps(report, indent=2) if args.json else _render(report))
    if sum(entry['status'] == 'ok' for entry in results.values()) < 2:
        return 2
    return 1 if summary['differ'] else 0


if __name__ == '__main__':
    sys.exit(main())
