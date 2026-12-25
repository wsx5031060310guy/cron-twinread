"""Read the schedules in a crontab file. Nothing in the file is ever executed."""
import re
import sys
from pathlib import Path, PurePosixPath

ALIASES = {
    '@hourly': '0 * * * *',
    '@daily': '0 0 * * *',
    '@midnight': '0 0 * * *',
    '@weekly': '0 0 * * 0',
    '@monthly': '0 0 1 * *',
    '@yearly': '0 0 1 1 *',
    '@annually': '0 0 1 1 *',
}
FIELD_NAMES = ('minute', 'hour', 'day of month', 'month', 'day of week')
# Anything else in the first five words is not a schedule. It may be a piece of a
# command, so it must never reach the report: commands can contain passwords.
FIELD = re.compile(
    r'(?:[0-9*?,/#~LWH-]'
    r'|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?'
    r'|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?'
    r'|(?:sun|mon|fri)(?:day)?|tue(?:sday)?|wed(?:nesday)?|thu(?:rsday)?|sat(?:urday)?)+',
    re.IGNORECASE | re.ASCII)
# cron tries this before it tries a schedule: NAME = value, where NAME may be quoted.
SETTING = re.compile(r'''("[^"]*"|'[^']*'|[^\s="']+)[ \t]*=[ \t]*(.*)''', re.DOTALL)
# Accounts that own system jobs and are not also the names of common commands.
SYSTEM_USERS = frozenset(('root', 'nobody', 'daemon', 'www-data', 'apache', 'postgres',
                          'ubuntu', 'ec2-user', 'debian', 'deploy'))


def read_crontab(path):
    """The text of a crontab. Commands need not be valid UTF-8; the schedules around them still count."""
    data = sys.stdin.buffer.read() if path == '-' else Path(path).read_bytes()
    return data.decode('utf-8', 'surrogateescape').removeprefix('﻿')


def _unquote(value):
    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'' else value


def _schedule(line):
    """Split a line into (schedule as written, five fields or None for @reboot, the rest).

    Raises ValueError with a reason that does not quote the line."""
    if line.startswith('@'):
        source, *rest = re.split(r'[ \t]+', line, maxsplit=1)
        if source != '@reboot' and source not in ALIASES:
            raise ValueError('unknown @ name (known: @reboot, ' + ', '.join(ALIASES) + ')')
        return source, ALIASES.get(source), rest[0] if rest else ''
    words = re.split(r'[ \t]+', line, maxsplit=5)
    for position, (name, word) in enumerate(zip(FIELD_NAMES, words), 1):
        if not FIELD.fullmatch(word):
            raise ValueError(f'expected five schedule fields, but word {position} ({name}) is not one')
    if len(words) < 5:
        raise ValueError(f'expected five schedule fields, found {len(words)}')
    rest = words[5] if len(words) > 5 else ''
    return line[:len(line) - len(rest)].rstrip(' \t'), ' '.join(words[:5]), rest


def parse_crontab(text, system=False):
    """Sort the lines of a crontab into schedules, skipped lines and malformed lines.

    A schedule's tz is the CRON_TZ in effect for it, or None. zones maps every CRON_TZ
    value to the first line that sets it. unmarked_system_line is the first line that
    seems to name a user although system is false.
    """
    result = {'entries': [], 'skipped': {'blank': 0, 'comment': 0, 'environment': 0, 'reboot': 0},
              'reboot_lines': [], 'malformed': [], 'zones': {}, 'unmarked_system_line': None}
    skipped = result['skipped']
    tz = None
    lines = text.split('\n')  # only a newline ends a line for cron
    if not lines[-1]:
        lines.pop()
    for number, line in enumerate(lines, 1):
        line = line.strip(' \t\r')
        if not line:
            skipped['blank'] += 1
            continue
        if line.startswith('#'):
            skipped['comment'] += 1
            continue
        setting = SETTING.fullmatch(line)
        if setting:
            skipped['environment'] += 1
            if _unquote(setting[1]) == 'CRON_TZ':
                tz = _unquote(setting[2]) or None  # an empty value ends the previous one
                if tz:
                    result['zones'].setdefault(tz, number)
            continue
        try:
            source, expr, rest = _schedule(line)
            user = None
            if system:
                user, *command = re.split(r'[ \t]+', rest, maxsplit=1)
                rest = command[0] if command else ''
            if not rest:
                raise ValueError('expected a user name and a command after the schedule' if system
                                 else 'no command after the schedule')
        except ValueError as exc:
            result['malformed'].append({'line': number, 'reason': str(exc)})
            continue
        words = rest.split(maxsplit=1)
        if (not system and result['unmarked_system_line'] is None
                and len(words) == 2 and words[0] in SYSTEM_USERS):
            result['unmarked_system_line'] = number
        if expr is None:
            skipped['reboot'] += 1
            result['reboot_lines'].append(number)
            continue
        result['entries'].append({'line': number, 'source': source, 'expr': expr, 'tz': tz,
                                  'user': user, 'command': rest})
    return result


def is_system_path(path):
    path = PurePosixPath(path)
    return path == PurePosixPath('/etc/crontab') or path.parent == PurePosixPath('/etc/cron.d')
