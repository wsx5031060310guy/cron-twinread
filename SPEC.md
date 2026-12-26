# cron-twinread v1 Spec (2026-12-10)

## One-liner

Pass the same cron expression to the scheduling libraries actually used in Python and Node, compute the next N run times from the same starting point for each (and, if those are all the same, the first run of each day for 35 more days), group them to show which libraries interpret it differently and which reject it outright, and explain how they differ (e.g., "skips runs A has", "differs around a DST change").

Users: teams whose schedules are written for one library and actually run on another (Airflow uses croniter, BullMQ uses cron-parser, Celery beat, APScheduler), as well as the coding agents writing schedules for them.

## Scope

**In scope:**
- Command `cron-twinread [EXPR ...]`, options (at least one expression must come from arguments or `--file`, unless `--crontab` is given or `--install-js` is used alone):
  - `--file PATH`: read one expression per nonblank line, stripping surrounding whitespace and ignoring a leading UTF-8 byte order mark; `-` reads stdin. File expressions follow positional ones.
  - `--crontab PATH`: read the schedules of a crontab file; `-` reads stdin. Cannot be combined with expressions or `--file` (exit code 3). See "Crontab files".
  - `--system`: the `--crontab` file has a user name before the command (`/etc/crontab` format).
  - `--show-commands`: include commands in the `--crontab` report.
  - `--from ISO8601`: starting point. If no timezone is specified, treat it as local time in `--tz`. A timestamp without an offset in a DST gap exits with code 3; a repeated local time uses its first occurrence. Defaults to the current time (UTC, seconds truncated). Supported UTC years are 0002–9993.
  - `--tz NAME`: IANA timezone name, default `UTC`.
  - `--count N`: number of runs to compute per library, 1–20, default 5. If these runs are all the same, later days are compared too; see "Later days".
  - `--libs LIST`: comma-separated, run only the specified libraries; default all six.
  - `--json`: print the JSON report instead of text.
  - `--install-js`: install the Node libraries into the cache directory (see below).
  - `--version`: print `cron-twinread <version>` and exit with code 0.
  - `-h`, `--help`: print usage and option descriptions and exit with code 0.
- Six libraries, with fixed names and order (referred to below as "standard order"): `croniter`, `apscheduler`, `celery`, `cron-parser`, `croner`, `cron`.
- Output must include the version of each library for that run, since version updates can change interpretation.

**Out of scope (v1):**
- Kubernetes CronJob, GitHub Actions, systemd timer, Vixie cron itself: there is no way to query them locally for the next run time. Document this in the README.
- node-schedule (uses cron-parser 4.x internally), node-cron.
- Finding or reading the system's own crontabs, running anything in a crontab, MCP server, auto-fixing expressions.

## Package

- PyPI name `cron-twinread`; import name `cron_twinread`; command `cron-twinread` (`pyproject.toml` is already written; do not change dependencies or versions).
- `src/` layout, Python `>=3.11`. Runtime dependencies are only `croniter`, `APScheduler<4`, and `celery`; everything else uses only the standard library (`zoneinfo` for timezones).
- Managed with uv: `uv run pytest` must run out of the box. `uv.lock` must be committed. Acceptance values were measured against the versions pinned in `[tool.uv] constraint-dependencies`.
- Version number is defined only in `pyproject.toml`. `__version__` is read via `importlib.metadata.version("cron-twinread")`.
- Files:
  - `src/cron_twinread/libs.py`: adapters for the six libraries, availability and version detection, `--install-js`.
  - `src/cron_twinread/js_runner.js`: Node-side script (shipped as package data; already configured in `pyproject.toml`).
  - `src/cron_twinread/compare.py`: grouping, difference kinds, notes, report data structures.
  - `src/cron_twinread/crontab.py`: splits a crontab file into schedules, skipped lines and malformed lines.
  - `src/cron_twinread/cli.py`: argparse, text and JSON output, exit codes.
  - `src/cron_twinread/__init__.py`
- Pre-prepared files (do not modify):
  - `tests/expected.json`: results (UTC timestamps) measured on 2026-12-10 for 22 expressions across all six libraries.
  - `tests/package.json`, `tests/package-lock.json`: pin the test Node libraries to cron-parser 5.10.7, croner 11.1.0, cron 4.4.2. Install with `npm ci --prefix tests --ignore-scripts`.

## Time Rules

- All libraries receive the same starting point and each returns the first `count` run times **strictly after the starting point**.
- Comparisons always use UTC timestamps, accurate to the second.
- For display, always convert from the UTC timestamp to `--tz` (`astimezone(ZoneInfo(tz))`), and **never reuse the UTC offset attached by the library itself**. In practice, APScheduler tags the nonexistent local time 02:30 as `-05:00`.
- The search ceiling is 5 years after the starting point. Stop if no more runs are found beyond that and return whatever was found so far (possibly empty).

## Libraries

First check whether each library is available:
- Available: include `version`.
- `skipped`: include `reason`. The three Python libraries are required dependencies and are only skipped if importing fails.

Each available library returns one result per expression:
- `ok`: `runs` is a list of UTC timestamps, possibly empty (the library accepted the expression, but it never fires).
- `rejects`: the library raises any exception. Include `error`: the first line of the exception message, up to 200 characters. Cron expressions are not secrets, so the message can be printed as-is.

| Name | How to compute | Version |
|---|---|---|
| `croniter` | `croniter(expr, start)`, where `start` is the starting point converted to `--tz`; call `get_next(datetime)` `count` times. Use all default parameters (`day_or=True`; with 6 fields, seconds is the last field). | `importlib.metadata.version("croniter")` |
| `apscheduler` | `CronTrigger.from_crontab(expr, timezone=ZoneInfo(tz))`. Repeatedly call `get_next_fire_time(None, now)`, with the first `now` being the starting point plus 1 microsecond, and each subsequent one being the previous result plus 1 microsecond; stop on `None`. **To add 1 microsecond, convert to UTC first, add, then convert back to `--tz`**: adding directly on a timezone-aware datetime uses wall-clock arithmetic and gets stuck returning the same instant during the DST fall-back hour (verified in testing). | `importlib.metadata.version("APScheduler")` |
| `celery` | Accepts only 5 fields; otherwise rejects with message `celery crontab takes exactly 5 fields` (including aliases like `@daily`). Create a `Celery(set_as_current=False)` app with `conf.timezone = tz` and `conf.enable_utc = True`, then construct `crontab(minute=, hour=, day_of_month=, month_of_year=, day_of_week=, app=app, nowfun=...)`; any exception during construction counts as rejects. **Next run follows beat's behavior**: starting from the previous run time `last` (initially the starting point), find the first whole minute `t > last` such that when `nowfun` returns `t` (converted to `--tz`), the first value returned by `is_due(last_run_at=last)` is `True`; once found, set `last` to `t`. The tests contain a minute-by-minute reference implementation; the production implementation may use `remaining_estimate` to jump nearby and then scan minute by minute, but results must match the reference implementation and the full test suite must finish within 60 seconds. | `importlib.metadata.version("celery")` |
| `cron-parser` | Node: `CronExpressionParser.parse(expr, {currentDate: new Date(startMs), tz})`, call `next()` `count` times. If it reports `loop limit exceeded` after at least one run, keep the runs found so far; with no run found, it counts as rejects. | Library's `package.json` |
| `croner` | Node: `new Cron(expr, {timezone: tz, paused: true}).nextRuns(count, new Date(startMs))`. | Same as above |
| `cron` | Node (`cron` on npm, kelektiv/node-cron): `new CronTime(expr, tz)`, repeatedly call `getNextDateFrom(prev, tz)`, starting from the starting point on the first call. The library gives up 8 years after the current clock; when `prev` is later than now, move the clock of its `luxon` to `prev` plus one day during the call, so the 8 years count from `prev`. | Same as above |

### Node side

- Spawn only one `node js_runner.js` subprocess per comparison and time zone (without using a shell): one for the first N runs, and one for the later days of all expressions that need them, never one per day or per expression. Pass JSON over stdin: start time in milliseconds, timezone, count, list of expressions, libraries to run, and search paths. Read JSON from stdout: each library's version and path (or reason if not found), plus each expression's `runs` (in milliseconds) or `error`.
- Library resolution: `require.resolve(name, {paths: [process.cwd(), cacheDir]})`. **The current directory takes precedence**, because the versions installed in the user's project are the ones they actually run. Determine the version by walking up from the resolved file to the first `package.json` whose `name` matches the library name. Tests must be able to point the search path to `tests/`.
- If `node` is not found: all three Node libraries are skipped with reason `node not found`. If a specific library is not found: reason `not installed (run cron-twinread --install-js, or run from a project that has it)`.
- Subprocess timeout is 30 seconds; on timeout, all three are skipped with reason `node timed out`. For later days the request has `dayStarts` (the starts of the local dates, in milliseconds) instead of `count`; the timeout is the same, and each library stops after 9 seconds so that a slow one does not use up the time of the others.

### `--install-js`

- Cache directory: `$XDG_CACHE_HOME/cron-twinread/node`, or `~/.cache/cron-twinread/node` if unset.
- Print the command to be executed first, then run it (without a shell): `npm install --prefix <cache-dir> --ignore-scripts --no-audit --no-fund cron-parser@5.10.7 croner@11.1.0 cron@4.4.2`.
- On success, exit with code 0 if no expressions were given; otherwise proceed to comparison. If `npm` is not found or installation fails, exit with code 3.

## Crontab files

`--crontab` was added after 0.3.1. `--file` still takes bare expressions. The file is only read; nothing in it is executed.

- Only a newline ends a line. Spaces, tabs and a carriage return around a line are dropped, as is a leading UTF-8 byte order mark. Bytes that are not UTF-8 are accepted. Line numbers start at 1 and count every line.
- Each line is the first of these that matches:
  1. Blank, or a comment (the first character is `#`): skipped. A `#` or `%` later in a line belongs to the command.
  2. `NAME=value`, with optional spaces around `=` and optional quotes around either side: an environment setting, skipped.
  3. A schedule: five fields separated by spaces or tabs, or an `@` name, followed by a command. With `--system`, a user name comes before the command.
  4. Anything else is malformed.
- A field may contain digits, `* ? , / - # ~`, `L`, `W`, `H`, and English month and weekday names. Any other word is not a field, so the line is malformed. This keeps pieces of a command out of the report. Whether the values make sense is left to the libraries.
- `CRON_TZ` applies to the lines below it until the next `CRON_TZ`; an empty value goes back to `--tz`. `TZ` only affects commands and is ignored. An unknown `CRON_TZ` ends the run with exit code 3 and its line number. All schedules start from the same instant; `--from` without an offset is read in `--tz`. A library that is skipped in one time zone is skipped for the whole report.
- `@hourly`, `@daily`, `@midnight`, `@weekly`, `@monthly`, `@yearly` and `@annually` are replaced by five fields (`@weekly` is `0 0 * * 0`) before the comparison. `@reboot` is skipped and its line listed. Names are lower case, as in cron.
- Malformed lines are listed on stderr as `cron-twinread: error: --crontab line N: <reason>`. The other lines are compared, and the exit code is 3 whatever the comparison finds.
- A file with no schedule to compare prints only an error and exits with 3.
- Without `--system`, a warning on stderr points out a file that looks like the system format: its path is `/etc/crontab` or in `/etc/cron.d`, or a command starts with a common system account such as `root`. The file is still read as a user crontab.
- Commands, user names and setting values are never printed, on stdout or stderr, unless `--show-commands` is given. The one exception is the name in an unknown `CRON_TZ`, if it is a single word.

## Comparison

Each expression is compared independently, considering only available libraries (skipped ones are excluded).

1. **Reading**: for an `ok` library, its reading is its sequence of UTC timestamps; for a `rejects` library, its reading is simply "rejects", regardless of the error message.
2. **Grouping**: libraries with the same reading are grouped together. If there is only one group, status is `same`; otherwise `differ`.
3. **Group ordering**: larger groups come first; on a tie, compare each group's earliest member in standard order, with the earlier one first. The first group is labeled `A`, followed by `B`, `C`, and so on.
4. **Difference kind**: group A has no kind (`null`). Each other group is compared against group A by checking the following rules **in order**, stopping at the first match. Let `a` be group A's reading and `x` be this group's reading:

| Kind | Condition | Description text (for text output) |
|---|---|---|
| `rejects` | x is a rejection | rejects the expression |
| `accepts` | a is a rejection, x has at least one run | accepts it where A rejects |
| `never_runs` | x is an empty list | accepted, but never runs |
| `runs_anyway` | a is an empty list, x has at least one run | runs where A never runs |
| `dst` | the earlier of the two timestamps at the first difference (or the only one) falls between the start of the span affected by a UTC offset change in `--tz` (the change minus the size of the shift) and 26 hours after the change. Readings that already disagree before that span are not explained by the change. In addition, either that timestamp is in the skipped or repeated hour (within the size of the shift on either side of the change) and both readings have a run in that hour, or the two readings are equal once runs in such spans are left out, through `min(last of a, last of x)`; otherwise they read the fields differently | differs around a DST change |
| `fewer_runs` | the window is "after the starting point through `min(last of a, last of x)` (inclusive)"; if one reading has fewer runs, it has no more within the search ceiling, so the window goes through the last run of the longer one instead. Within the window, x's timestamps are a proper subset of a's | skips runs A has |
| `more_runs` | within the window, a's timestamps are a proper subset of x's | runs at times A does not |
| `different_times` | none of the above hold | runs at different times |

"First differing timestamp": when both sides have runs, the first index `i` where `a[i] != x[i]`; if one side runs out first, record that slot as `null`. In the report, every non-A group where both sides have runs must include `first_diff: {index, a, x}`, unless the difference is only in `later_diff` (see "Later days").

5. **Notes**: attached only when `differ`, inspecting only the literal expression, checked only for 5-field expressions (except `six_fields`, `extended_syntax`, `wrapping_range` and `@` aliases), in the order below:

| Code | Condition | Description text |
|---|---|---|
| `day_fields_both_set` | 5 fields, neither field 3 nor field 5 is `*` or `?` | day-of-month and day-of-week are both restricted: classic cron runs when either matches, some libraries need both |
| `numeric_weekday` | 5 fields, field 5 contains a digit, not counting a `#n` or `/n` right after a weekday name (`MON#1`, `MON-FRI/2`) | day-of-week uses numbers: classic cron reads 0 and 7 as Sunday, some libraries count from Monday or reject 7 |
| `six_fields` | 6 fields | six fields: libraries disagree on whether the extra field is seconds first, seconds last, or an error |
| `alias` | starts with `@` | @ aliases are not supported everywhere |
| `extended_syntax` | 5 or 6 fields, any field contains `?`, `#`, `L` or `W` (case-insensitive), not counting the letters of month and weekday names | L, W, # and ? are extensions; not every library accepts them, and some ignore them after a name |
| `wrapping_range` | 5 or 6 fields, an item in any comma-separated list is a range `a-b` or `a-b/n` of numbers or names whose end is not after its start (Sunday is 0 as a name), or which starts with `SUN` | a range ends at or before its start (22-2, FRI-MON, 5-5) or starts at SUN: some libraries wrap around, others reject it |

### Later days

Added after 0.3.1. The first N runs can all be the same although the expression is read differently: `0 9 * * 1-6` from a Tuesday only differs on Sunday.

1. **When**: status is `same`, at least two libraries are in the group, and they have runs, the last of which is before the end of the window. Otherwise nothing more is computed.
2. **Window**: the local dates (in the time zone of the expression) from the date of the starting point through 35 days after it. Every date starts at its real local midnight: the first instant with that date, also where a DST change skips 00:00. It is never the previous one plus 24 hours.
3. **Reading**: the first run on each local date in the window, at most one per date. The search continues from the run just found, as a scheduler does; if that gives another run on the same date, it jumps to one second before the next date. The number of searches therefore does not depend on how often the schedule runs.
4. **Left out**: a library that raises an error, times out, stops moving forward or stops early (croner after the year 2999, cron-parser with `loop limit exceeded`, cron when it finds no run in 8 years) is left out for that expression. It never causes a difference. With fewer than two libraries left, the result of the first N runs stands. A library that was left out is always named in the report, whatever the result.
5. **Result**: if the readings are all the same and no library was left out, the report is exactly what it is without this check. If they are the same (or fewer than two are left) but libraries were left out, status stays `same` and the exit code does not change, but the expression gets `"not_compared": [<names>]` in standard order: the later days are not confirmed for them. Otherwise status is `differ` and the exit code 1. Groups, their order and the kinds follow the rules above, applied to these readings; as they cover the same window, `fewer_runs` and `more_runs` look at all of it. `runs` still has the first N runs, and `first_diff` is `null`, because no listed run differs. The difference is in `later_diff`:

```json
"later_diff": {
  "same_runs": 5, "date": "2026-12-06",
  "groups": [{"label": "B", "date": "2026-12-06", "a": null, "x": "2026-12-06T09:00:00+00:00"}],
  "not_compared": []
}
```

- `same_runs`: how many first runs are the same. `date`: the first local date on which any group differs from group A.
- `groups`: for each group except A, its first date that differs from A, with the first run of A (`a`) and of this group (`x`) on that date, or `null` for no run.
- `not_compared`: the libraries that were left out; they are in no group.
- The field only exists when the difference was found this way. The `not_compared` next to `status` only exists when status is `same` and a library was left out.

Differences after the window (a DST change in half a year, February 29) and differences between later runs of one date (the second run in a repeated hour) are not found. The README says so.

### Later days

Added after 0.3.1. The first N runs can all be the same although the expression is read differently: `0 9 * * 1-6` from a Tuesday only differs on Sunday.

1. **When**: status is `same`, at least two libraries are in the group, and they have runs, the last of which is before the end of the window. Otherwise nothing more is computed.
2. **Window**: the local dates (in the time zone of the expression) from the date of the starting point through 35 days after it. Every date starts at its real local midnight: the first instant with that date, also where a DST change skips 00:00. It is never the previous one plus 24 hours.
3. **Reading**: the first run on each local date in the window, at most one per date. The search continues from the run just found, as a scheduler does; if that gives another run on the same date, it jumps to one second before the next date. The number of searches therefore does not depend on how often the schedule runs.
4. **Left out**: a library that raises an error, times out, stops moving forward or stops early (croner after the year 2999, cron-parser with `loop limit exceeded`, cron when it finds no run in 8 years) is left out for that expression. It never causes a difference. With fewer than two libraries left, the result of the first N runs stands. A library that was left out is always named in the report, whatever the result.
5. **Result**: if the readings are all the same and no library was left out, the report is exactly what it is without this check. If they are the same (or fewer than two are left) but libraries were left out, status stays `same` and the exit code does not change, but the expression gets `"not_compared": [<names>]` in standard order: the later days are not confirmed for them. Otherwise status is `differ` and the exit code 1. Groups, their order and the kinds follow the rules above, applied to these readings; as they cover the same window, `fewer_runs` and `more_runs` look at all of it. `runs` still has the first N runs, and `first_diff` is `null`, because no listed run differs. The difference is in `later_diff`:

```json
"later_diff": {
  "same_runs": 5, "date": "2026-12-06",
  "groups": [{"label": "B", "date": "2026-12-06", "a": null, "x": "2026-12-06T09:00:00+00:00"}],
  "not_compared": []
}
```

- `same_runs`: how many first runs are the same. `date`: the first local date on which any group differs from group A.
- `groups`: for each group except A, its first date that differs from A, with the first run of A (`a`) and of this group (`x`) on that date, or `null` for no run.
- `not_compared`: the libraries that were left out; they are in no group.
- The field only exists when the difference was found this way. The `not_compared` next to `status` only exists when status is `same` and a library was left out.

Differences after the window (a DST change in half a year, February 29) and differences between later runs of one date (the second run in a repeated hour) are not found. The README says so.

## Exit Codes

| Code | Meaning |
|---|---|
| 0 | At least 2 libraries available, every expression is `same`, also in the later days for the libraries not listed in `not_compared` (all rejecting also counts as same); also `--help`, `--version`, and a successful `--install-js` without expressions |
| 1 | At least 2 libraries available, at least one expression is `differ` |
| 2 | Fewer than 2 libraries available, cannot compare |
| 3 | Argument error: no expressions (and no `--install-js`), unreadable `--file` or `--crontab`, a crontab with a malformed line, an unknown `CRON_TZ` or no schedule, invalid `--from` format, nonexistent local time or unsupported year, nonexistent timezone, unrecognized name in `--libs`, `--count` out of range, or `--install-js` failed. argparse errors must also exit with 3, not 2 |

## Output

### Text (default)

```
cron-twinread 0.3.1  from Tue 2026-12-01 00:00 UTC  5 runs each
read by: croniter 7.0.0, apscheduler 3.11.3, celery 5.7.0, cron-parser 5.10.7, croner 11.1.0, cron 4.4.2
skipped: none

DIFF  0 0 1 * MON  2 different readings
  A  croniter, cron-parser, croner, cron
     Mon 2026-12-07 00:00, Mon 2026-12-14 00:00, Mon 2026-12-21 00:00, ...
  B  apscheduler, celery  -- skips runs A has
     Mon 2027-02-01 00:00, Mon 2027-03-01 00:00, Mon 2027-11-01 00:00, ...
     first differs at run 1: A has Mon 2026-12-07 00:00, this has Mon 2027-02-01 00:00
  note: day-of-month and day-of-week are both restricted: classic cron runs when either matches, some libraries need both

SAME  0 9 * * MON-FRI
     Tue 2026-12-01 09:00, Wed 2026-12-02 09:00, Thu 2026-12-03 09:00, ...

1 of 2 expressions read differently.
```

- On the first line, the starting point is followed by the `--tz` name (e.g., `from Sat 2027-03-13 00:00-05:00 America/New_York`).
- The command printed by `--install-js` and npm's output go to stderr; stdout contains only the report so `--json` can be parsed directly.
- Time format: `%a %Y-%m-%d %H:%M`; append `:%S` when seconds are non-zero; when `--tz` is not `UTC`, also append the UTC offset in `+HH:MM` format (e.g., `Sun 2027-03-14 03:30-04:00`), or `+HH:MM:SS` when the offset has non-zero seconds (historical local mean time, e.g., `+09:18:59` for Asia/Tokyo before 1888).
- List at most the first 3 runs per group, appending `, ...` if there are more; print `(no runs)` for an empty list.
- For groups with `first_diff`, add a line below the run times: `first differs at run N: A has <a>, this has <x>` (where N is index plus 1; `null` is printed as `nothing`). This line must always be printed, because differences often appear only after the 3rd run: in practice, `0 9 * * 1-5` in APScheduler matches the other libraries for the first 4 runs and only turns into Saturday on the 5th.
- When only a later day differs, that line is instead `same for the first N runs; first differs on <date>: A has <a>, this has <x>`, with the date as `Sun 2026-12-06` (`same for the first run` when only one was computed). Libraries that were left out follow after the groups, or after the runs of a `SAME` expression: `  not compared after the first N runs: <names>` (`first run` when only one was computed).
- Rejecting groups do not list run times; instead, print one line per library: `     <name>: <error>`.
- `skipped:` merges library names sharing the same reason with commas and displays them as `names — reason`, separating different reasons with semicolons. When Node libraries are not installed, shorten it to `cron-parser, croner, cron — not installed; run: cron-twinread --install-js` without repeating the install hint; if nothing is skipped, print `none`. In JSON, keep the full original `reason`.
- Print the expression verbatim after `DIFF`/`SAME`.
- With fewer than two libraries available, print `INCONCLUSIVE` instead of `SAME` and end with `Fewer than two libraries available; comparison inconclusive.`
- With `--crontab`, each expression starts with `line N: `. An `@` name is printed as `@weekly (0 0 * * 0)`, and `CRON_TZ=<name>` follows when the time zone is not `--tz`; its times are in that time zone. `--show-commands` adds a `  command: ` line, after a `  user: ` line with `--system`. The report ends with `Read 3 schedules; skipped 4 lines (1 comment, 2 environment, 1 @reboot).` and then the line numbers of `@reboot` and malformed lines, if any.

### JSON (`--json`)

```json
{
  "tool": "cron-twinread", "version": "0.3.1",
  "from": "2026-12-01T00:00:00+00:00", "tz": "UTC", "count": 5,
  "libraries": [{"name": "croniter", "status": "ok", "version": "7.0.0", "reason": null}],
  "expressions": [{
    "expr": "0 0 1 * MON", "status": "differ",
    "notes": [{"code": "day_fields_both_set", "text": "..."}],
    "groups": [{
      "label": "B", "libraries": ["apscheduler", "celery"],
      "kind": "fewer_runs", "kind_text": "skips runs A has",
      "runs": ["2027-02-01T00:00:00+00:00"], "errors": {},
      "first_diff": {"index": 0, "a": "2026-12-07T00:00:00+00:00", "x": "2027-02-01T00:00:00+00:00"}
    }]
  }],
  "summary": {"expressions": 2, "differ": 1, "exit_code": 1}
}
```

- `summary.exit_code` matches the process exit code. With fewer than two libraries available (exit code 2), `expressions` is `[]`, while `summary.expressions` still counts the inputs.
- `libraries` are in standard order, with `status` set to `ok` or `skipped`.
- Timestamps are always ISO 8601 converted to `--tz`, including the UTC offset. For rejecting groups, `runs` is `null` and `errors` is `{name: message}`; for other groups, `errors` is `{}`. For group A and groups without `first_diff`, `first_diff` is `null`.
- With `--crontab` only:
  - Each expression also has `line`, `source` (the schedule as written; `expr` has the five fields) and `tz`. `--show-commands` adds `command`, and `user` with `--system`.
  - `summary` also has `schedules`, `skipped_lines` and `malformed_lines`; together they add up to the lines in the file.
  - `crontab` is `{"skipped": {"blank": 0, "comment": 1, "environment": 2, "reboot": 1}, "reboot_lines": [7], "malformed": [{"line": 9, "reason": "..."}]}`.

## Tests

- `tests/test_libs.py`: run every library on every case in `expected.json` (using the case's `from` or `default_from` if absent; the case's `tz` or `UTC` if absent; count 5), comparing UTC timestamps or "rejects". Resolve Node libraries from `tests/`; skip with a reason if `node` or a library is not found.
- Celery reference implementation: write a minute-by-minute `is_due` version in the tests and compare it against the implementation on at least `dst_gap`, `dst_fold`, and `first_monday`.
- `tests/test_compare.py`: test grouping, group ordering, every difference kind, `first_diff`, and every note using synthetic data.
- `tests/test_cli.py`: exit codes 0, 1, 2, 3; verbatim comparison of text output for `0 0 1 * MON` (excluding the versions line); JSON structure; invalid `--libs` name, invalid timezone, and `--count 0` all returning 3; `--from` without a timezone using `--tz`.
- `tests/test_crontab.py`: crontab parsing, time zones, exit codes, and that commands are not printed. `tests/cli_baseline.json` holds output recorded with 0.3.1; expressions and `--file` must keep producing it byte for byte.
- `tests/test_later_differences.py`: later days: the result does not depend on the start date or the input mode, libraries that fail are left out, and dates start at the real local midnight.
- CI (`.github/workflows/test.yml`): `ubuntu-24.04`, Python 3.11 and 3.13, Node 24, `npm ci --prefix tests --ignore-scripts`, `uv run pytest -q -rs`. All libraries are installed in this environment, so there should be no skips.
- Publishing (`.github/workflows/publish.yml`): on GitHub release publication, upload to PyPI using Trusted Publishing (environment `pypi`, `id-token: write`), running tests before uploading. Use these exact Actions versions: `actions/checkout@v7.0.1`, `actions/setup-node@v7.2.0`, `astral-sh/setup-uv@v10.4.2`, `pypa/gh-action-pypi-publish@v1.14.3`.

## Agent skill

`skills/cron-twinread/SKILL.md` (in English), with `name` and `description` in frontmatter. Contents:
- When to use: schedules written for one library and run on another (e.g., migrating from Airflow to Celery beat, or from APScheduler to BullMQ); expressions restricting both day-of-month and day-of-week; numeric weekdays; `L`, `W`, `#`, `?`, or `@` aliases; scheduled times falling between 01:00 and 03:00 local time in a timezone with DST.
- How to run: `uvx cron-twinread '<expr>' --tz <tz>`; to also compare Node libraries, run `uvx cron-twinread --install-js` once first, or run inside a project directory that already has them installed.
- How to read the output and exit codes.
- Fixing principles: treat the library that actually executes the schedule as the source of truth rather than rewriting to make all six agree; safer patterns are using weekday names (`MON-FRI`), not restricting both day-of-month and day-of-week, avoiding `7`, and avoiding the DST transition hour.

## README

In English. Open with a one-sentence description, followed by actual execution outputs demonstrating three examples: `0 0 1 * MON`, `0 9 * * 1-5`, and `30 2 * * * --tz America/New_York` (**paste real output from running the tool, do not hand-write it**), then cover installation, options, exit codes, `--install-js`, unsupported schedulers (Kubernetes CronJob, GitHub Actions, systemd, Vixie cron) and why, and how versions affect results.
