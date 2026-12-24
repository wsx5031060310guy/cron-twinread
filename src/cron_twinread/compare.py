"""Group scheduler readings and explain differences."""
import re
from datetime import timedelta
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
    'extended_syntax': 'L, W, # and ? are extensions; not every library accepts them',
}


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


def _kind(a, x, first, start, zone):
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
    end = min(a[-1], x[-1]) if len(a) == len(x) else max(a, x, key=len)[-1]
    aa = {t for t in a if start < t <= end}
    xx = {t for t in x if start < t <= end}
    if xx < aa:
        return 'fewer_runs'
    if aa < xx:
        return 'more_runs'
    return 'different_times'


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
    # From the end, so that six fields are read seconds first, as in the Quartz style that uses these.
    if len(fields) in (5, 6) and ('?' in expr or re.search(r'[LW]', fields[-3], re.I) or re.search(r'[L#]', fields[-1], re.I)):
        codes.append('extended_syntax')
    return [{'code': code, 'text': NOTE_TEXT[code]} for code in codes]


def compare_expression(expr, readings, start, tz):
    zone = ZoneInfo(tz)
    buckets = {}
    for name in LIBRARIES:
        if name not in readings:
            continue
        reading = readings[name]
        runs = None if reading['status'] == 'rejects' else tuple(reading['runs'])
        key = ('rejects',) if runs is None else ('ok', runs)
        if key not in buckets:
            buckets[key] = {'libraries': [], 'raw': runs, 'errors': {}}
        buckets[key]['libraries'].append(name)
        if runs is None:
            buckets[key]['errors'][name] = reading['error']
    ordered = sorted(buckets.values(), key=lambda b: (-len(b['libraries']), LIBRARIES.index(b['libraries'][0])))
    groups = []
    for index, bucket in enumerate(ordered):
        runs = bucket['raw']
        first = None if index == 0 else _first_diff(ordered[0]['raw'], runs, zone)
        kind = None if index == 0 else _kind(ordered[0]['raw'], runs, first, start, zone)
        groups.append({'label': chr(65 + index), 'libraries': bucket['libraries'],
                       'kind': kind, 'kind_text': KIND_TEXT[kind] if kind else None,
                       'runs': None if runs is None else [_iso(t, zone) for t in runs],
                       'errors': bucket['errors'], 'first_diff': first})
    status = 'same' if len(groups) <= 1 else 'differ'
    return {'expr': expr, 'status': status, 'notes': _notes(expr) if status == 'differ' else [], 'groups': groups}
