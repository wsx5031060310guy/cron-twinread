"""Group scheduler readings and explain differences."""
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .libs import LIBRARIES

# How long after a DST change a run can still be moved or lost because of it.
DST_REACH = timedelta(hours=26)

KIND_TEXT = {
    'rejects': 'rejects the expression',
    'accepts': 'accepts it where A rejects',
    'never_runs': 'accepted, but never runs',
    'runs_anyway': 'runs where A never runs',
    'dst': 'differs around a DST change',
    'fewer_runs': 'skips runs A has',
    'more_runs': 'runs at times A does not',
    'different_times': 'runs at different times',
}
NOTE_TEXT = {
    'day_fields_both_set': 'day-of-month and day-of-week are both restricted: classic cron runs when either matches, some libraries need both',
    'numeric_weekday': 'day-of-week uses numbers: classic cron reads 0 and 7 as Sunday, some libraries count from Monday or reject 7',
    'six_fields': 'six fields: libraries disagree on whether the extra field is seconds first, seconds last, or an error',
    'alias': '@ aliases are not supported everywhere',
    'extended_syntax': 'L, W, # and ? are extensions; not every library accepts them, and some ignore them after a name',
    'wrapping_range': 'a range ends at or before its start (22-2, FRI-MON, 5-5) or starts at SUN: some libraries wrap around, others reject it',
}
# Month and weekday names, short or in full, so that their letters are not taken for L or W.
NAME = re.compile(r'jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?'
                  r'|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?'
                  r'|(?:sun|mon|fri)(?:day)?|tue(?:sday)?|wed(?:nesday)?|thu(?:rsday)?|sat(?:urday)?', re.I)
RANGE = re.compile(r'([0-9]{1,9}|[A-Z]+)-([0-9]{1,9}|[A-Z]+)(?:/[0-9]+)?')
VALUES = {name: value for names, first in (('SUN MON TUE WED THU FRI SAT', 0),
                                           ('JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC', 1))
          for value, name in enumerate(names.split(), first)}


def _iso(value, zone):
    return value.astimezone(zone).isoformat() if value is not None else None


def _first_diff(a, x, zone):
    if not a or not x:
        return None
    for i in range(max(len(a), len(x))):
        av = a[i] if i < len(a) else None
        xv = x[i] if i < len(x) else None
        if av != xv:
            return {'index': i, 'a': _iso(av, zone), 'x': _iso(xv, zone)}
    return None


def _near_dst(value, zone, day_after=True):
    """Whether value is in the hour a DST change skips or repeats, or (with day_after) up to 26 hours after the change."""
    def offset(delta):
        return (value + delta).astimezone(zone).utcoffset()

    shift = abs(offset(DST_REACH) - offset(-DST_REACH))
    return offset(-DST_REACH if day_after else -shift) != offset(shift)


def _dst_explains(a, x, first, zone):
    """Whether a DST change accounts for the first difference between two readings that both have runs."""
    moment = min(runs[first['index']] for runs in (a, x) if first['index'] < len(runs))
    # A DST change cannot explain readings that already disagree before it.
    if not _near_dst(moment, zone):
        return False
    # They first differ in the skipped or repeated hour, and both run in it.
    # A shared run there does not explain a difference that starts the day after.
    if _near_dst(moment, zone, day_after=False) and all(any(abs(t - moment) <= DST_REACH and _near_dst(t, zone, day_after=False) for t in runs) for runs in (a, x)):
        return True
    # Otherwise one of them has no run there. If they also disagree away from
    # DST changes, they read the fields differently.
    end = min(a[-1], x[-1])
    aa, xx = ({t for t in runs if t <= end and not _near_dst(t, zone)} for runs in (a, x))
    return aa == xx


def _kind(a, x, first, start, zone, same_window=False):
    if x is None:
        return 'rejects'
    if a is None:
        return 'accepts' if x else 'never_runs'
    if not x:
        return 'never_runs'
    if not a:
        return 'runs_anyway'
    if first and _dst_explains(a, x, first, zone):
        return 'dst'
    # Both were asked for the same number of runs, so the shorter one has no more
    # within the five-year search: whatever the longer one still has counts.
    # Readings that cover the same window count in full.
    end = max(a[-1], x[-1]) if same_window else min(a[-1], x[-1]) if len(a) == len(x) else max(a, x, key=len)[-1]
    aa = {t for t in a if start < t <= end}
    xx = {t for t in x if start < t <= end}
    if xx < aa:
        return 'fewer_runs'
    if aa < xx:
        return 'more_runs'
    return 'different_times'


def _has_wrapping_range(expr):
    """Whether a range ends at or before its start in some library: 22-2, FRI-MON, and SUN-MON where weeks start on Monday."""
    for item in re.split(r'[\s,]+', expr.upper()):
        match = RANGE.fullmatch(item)
        if match:
            first, last = (int(end) if end.isdigit() else VALUES.get(end[:3]) for end in match.groups())
            if first is not None and last is not None and (first >= last or match[1].startswith('SUN')):
                return True
    return False


def _notes(expr):
    fields = expr.split()
    codes = []
    if len(fields) == 5:
        if fields[2] not in ('*', '?') and fields[4] not in ('*', '?'):
            codes.append('day_fields_both_set')
        # In MON#1 or MON-FRI/2 the number does not pick a weekday; in */2 it counts from the library's first one.
        if re.search(r'\d', re.sub(r'([A-Z])[#/]\d+', r'\1', fields[4], flags=re.I)):
            codes.append('numeric_weekday')
    if len(fields) == 6:
        codes.append('six_fields')
    if expr.lstrip().startswith('@'):
        codes.append('alias')
    # In any field: six fields may have seconds first or last, and some libraries ignore the end of JAN#1 or FRIW.
    if len(fields) in (5, 6) and re.search(r'[LW#?]', NAME.sub('', expr), re.I):
        codes.append('extended_syntax')
    if len(fields) in (5, 6) and _has_wrapping_range(expr):
        codes.append('wrapping_range')
    return [{'code': code, 'text': NOTE_TEXT[code]} for code in codes]


def _group(readings):
    """Libraries with the same reading together, the largest group first."""
    buckets = {}
    for name in LIBRARIES:
        if name in readings:
            buckets.setdefault(readings[name], []).append(name)
    return sorted(buckets.items(), key=lambda bucket: (-len(bucket[1]), LIBRARIES.index(bucket[1][0])))


def _row(index, names, runs, kind, zone, errors, first):
    return {'label': chr(65 + index), 'libraries': names, 'kind': kind, 'kind_text': KIND_TEXT[kind] if kind else None,
            'runs': None if runs is None else [_iso(t, zone) for t in runs], 'errors': errors, 'first_diff': first}


def compare_expression(expr, readings, start, tz):
    zone = ZoneInfo(tz)
    ordered = _group({name: None if reading['status'] == 'rejects' else tuple(reading['runs'])
                      for name, reading in readings.items()})
    groups = []
    for index, (runs, names) in enumerate(ordered):
        first = None if index == 0 else _first_diff(ordered[0][0], runs, zone)
        kind = None if index == 0 else _kind(ordered[0][0], runs, first, start, zone)
        errors = {name: readings[name]['error'] for name in names} if runs is None else {}
        groups.append(_row(index, names, runs, kind, zone, errors, first))
    status = 'same' if len(groups) <= 1 else 'differ'
    return {'expr': expr, 'status': status, 'notes': _notes(expr) if status == 'differ' else [], 'groups': groups}


def needs_later_check(result, end):
    """Whether two or more libraries agree on runs that stop before end, so that a later one can still differ."""
    if result['status'] != 'same' or not result['groups']:
        return False
    group = result['groups'][0]
    return len(group['libraries']) >= 2 and bool(group['runs']) and datetime.fromisoformat(group['runs'][-1]) < end


def compare_later(result, days, start, tz):
    """The result of compare_expression, or a 'differ' one if the first runs of each day in days are not all the same.

    days has only the libraries that could be asked, as run_days returns them. The others are listed in
    'not_compared', also if no difference was found: the later days are not confirmed for them.
    """
    same = result['groups'][0]
    not_compared = [name for name in same['libraries'] if name not in days]
    zone = ZoneInfo(tz)
    # One run per date, also where a clock change repeats a date.
    ordered = _group({name: tuple({run.astimezone(zone).date(): run for run in reversed(runs)}.values())[::-1]
                      for name, runs in days.items()})
    if len(ordered) < 2:
        return {**result, 'not_compared': not_compared} if not_compared else result
    runs = [datetime.fromisoformat(run) for run in same['runs']]
    by_date = [{run.astimezone(zone).date(): run for run in reading} for reading, _ in ordered]
    groups, later = [], []
    for index, (reading, names) in enumerate(ordered):
        kind = None
        if index:
            a, x = by_date[0], by_date[index]
            date = min(date for date in a.keys() | x.keys() if a.get(date) != x.get(date))
            later.append({'label': chr(65 + index), 'date': date.isoformat(),
                          'a': _iso(a.get(date), zone), 'x': _iso(x.get(date), zone)})
            kind = _kind(ordered[0][0], reading, _first_diff(ordered[0][0], reading, zone), start, zone, same_window=True)
        groups.append(_row(index, names, runs, kind, zone, {}, None))
    return {**result, 'status': 'differ', 'notes': _notes(result['expr']), 'groups': groups,
            'later_diff': {'same_runs': len(runs), 'date': min(entry['date'] for entry in later), 'groups': later,
                           'not_compared': not_compared}}
