# cron-twinread

The same cron expression can mean different things to different scheduler libraries. `cron-twinread` asks six of them, three Python and three Node, when an expression runs next. It starts them all from the same instant and lists where their answers disagree.

```console
$ uvx cron-twinread '0 0 1 * MON'
```

Python 3.11 or newer is required. On a first run without the Node libraries, this compares only croniter, APScheduler and Celery; the A/B groups for the first example are reversed from the six-library output below. Run `uvx cron-twinread --install-js` first to include the three Node libraries.

## What it finds

Measured with croniter 7.0.0, APScheduler 3.11.3, Celery 5.7.0, cron-parser 5.10.7, croner 11.1.0 and cron 4.4.2 (the cases are in [`tests/expected.json`](tests/expected.json)):

| Expression | What happens |
|---|---|
| `0 0 1 * MON` | croniter and the three Node libraries run on the 1st **or** on any Monday. APScheduler and Celery run only when the 1st **is** a Monday. From 2026-12-01, the next run is 2026-12-07 for the first group and 2027-02-01 for the second. |
| `0 9 * * 1-5` | APScheduler 3.x `CronTrigger.from_crontab` counts numeric weekdays from Monday = 0, so this runs Tuesday to Saturday. |
| `0 12 * * 0` | APScheduler runs this on Mondays; the other five run it on Sundays. |
| `0 0 * * 7` | APScheduler and Celery reject it. The other four run it on Sundays. |
| `30 2 * * *`, `America/New_York`, spring-forward day | croniter, croner and cron run at 03:00. APScheduler, Celery and cron-parser run at 03:30. |
| `30 1 * * *`, `America/New_York`, fall-back day | croniter and APScheduler run twice, at 01:30 EDT and again at 01:30 EST. The others run once. |
| `30 0 0 * * *` (six fields) | The Node libraries read the first field as seconds. croniter reads the last field as seconds, so it sees day-of-month 0 and rejects it. APScheduler and Celery reject six fields. |
| `0 0 31 2 *` | APScheduler and croner accept it but never run it. The others reject it. |

Airflow uses croniter for its cron schedules, and BullMQ uses cron-parser for its repeatable jobs. So moving a schedule from Airflow to Celery beat or BullMQ can change when it runs, and nothing reports an error.

## Examples

Real output, from a directory where the Node libraries are installed (or after `cron-twinread --install-js` in a directory outside a project with its own Node libraries). Each example finds a difference and exits with code 1; that is an expected comparison result. A shell script using `set -e`, or a CI job, must handle that exit code if differences are expected.

```console
$ cron-twinread '0 0 1 * MON' --from 2026-12-01T00:00:00Z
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

1 of 1 expressions read differently.
```

The first three runs can match, so each group also shows where it first differs from group A:

```console
$ cron-twinread '0 9 * * 1-5' --from 2026-12-01T00:00:00Z
cron-twinread 0.3.1  from Tue 2026-12-01 00:00 UTC  5 runs each
read by: croniter 7.0.0, apscheduler 3.11.3, celery 5.7.0, cron-parser 5.10.7, croner 11.1.0, cron 4.4.2
skipped: none

DIFF  0 9 * * 1-5  2 different readings
  A  croniter, celery, cron-parser, croner, cron
     Tue 2026-12-01 09:00, Wed 2026-12-02 09:00, Thu 2026-12-03 09:00, ...
  B  apscheduler  -- runs at times A does not
     Tue 2026-12-01 09:00, Wed 2026-12-02 09:00, Thu 2026-12-03 09:00, ...
     first differs at run 5: A has Mon 2026-12-07 09:00, this has Sat 2026-12-05 09:00
  note: day-of-week uses numbers: classic cron reads 0 and 7 as Sunday, some libraries count from Monday or reject 7

1 of 1 expressions read differently.
```

Libraries can also agree on every listed run and differ a few days later. If the first runs (5 by default) are all the same, the first run of each day is compared for 35 more days. This needs a version newer than 0.3.1; 0.3.1 and earlier print `SAME` here. (The output below comes from the unreleased code, which still calls itself 0.3.1.)

```console
$ cron-twinread '*/30 9-17 * * 1-5' --from 2026-12-01T00:00:00Z
cron-twinread 0.3.1  from Tue 2026-12-01 00:00 UTC  5 runs each
read by: croniter 7.0.0, apscheduler 3.11.3, celery 5.7.0, cron-parser 5.10.7, croner 11.1.0, cron 4.4.2
skipped: none

DIFF  */30 9-17 * * 1-5  2 different readings
  A  croniter, celery, cron-parser, croner, cron
     Tue 2026-12-01 09:00, Tue 2026-12-01 09:30, Tue 2026-12-01 10:00, ...
  B  apscheduler  -- runs at different times
     Tue 2026-12-01 09:00, Tue 2026-12-01 09:30, Tue 2026-12-01 10:00, ...
     same for the first 5 runs; first differs on Sat 2026-12-05: A has nothing, this has Sat 2026-12-05 09:00
  note: day-of-week uses numbers: classic cron reads 0 and 7 as Sunday, some libraries count from Monday or reject 7

1 of 1 expressions read differently.
```

```console
$ cron-twinread '30 2 * * *' --tz America/New_York --from 2027-03-13T00:00:00-05:00
cron-twinread 0.3.1  from Sat 2027-03-13 00:00-05:00 America/New_York  5 runs each
read by: croniter 7.0.0, apscheduler 3.11.3, celery 5.7.0, cron-parser 5.10.7, croner 11.1.0, cron 4.4.2
skipped: none

DIFF  30 2 * * *  2 different readings
  A  croniter, croner, cron
     Sat 2027-03-13 02:30-05:00, Sun 2027-03-14 03:00-04:00, Mon 2027-03-15 02:30-04:00, ...
  B  apscheduler, celery, cron-parser  -- differs around a DST change
     Sat 2027-03-13 02:30-05:00, Sun 2027-03-14 03:30-04:00, Mon 2027-03-15 02:30-04:00, ...
     first differs at run 2: A has Sun 2027-03-14 03:00-04:00, this has Sun 2027-03-14 03:30-04:00

1 of 1 expressions read differently.
```

## What SAME means

`SAME` means that the libraries agree on the first `--count` runs, and on the first run of every local date from the start date through 35 days after it. That covers every weekday and the end of a month, so the result for numeric weekdays no longer depends on the day you run it. It is not a proof that they always agree. Not covered:

- **Differences that start more than 35 days later**, such as a DST change in half a year or February 29. Check those yourself with a `--from` shortly before that date, for example `--from 2027-03-13T00:00:00 --tz America/New_York`.
- **Differences later on the same day**, after its first run. In the hour that a DST change repeats, some libraries run twice; use a `--from` on that day to see it.
- **A library that fails, times out or stops early in the second comparison.** It is left out of it and cannot cause a `DIFF`. If fewer than two libraries remain, the result of the first runs stands. The report names every library that was left out, also under `SAME`: `not compared after the first 5 runs: croner` in text, `not_compared` in JSON. For those libraries, `SAME` only covers the first runs, and the exit code is still 0, so a check that needs the full 35 days should also look for `not_compared`.

This check also needs a version newer than 0.3.1. In 0.3.1 and earlier, `SAME` only covers the first `--count` runs. A check in CI that passed with those versions can exit with code 1 after the upgrade; the difference was already there.

## Check a crontab file

`--crontab` reads a real crontab, with its comments, settings and commands, and reports each schedule by line number. It needs a version newer than 0.3.1; 0.3.1 and earlier do not have it. (The output below comes from the unreleased code, which still calls itself 0.3.1.)

```console
$ cat crontab.txt
# nightly jobs
SHELL=/bin/bash
0 3 * * * /usr/local/bin/backup.sh
0 0 1 * MON /usr/local/bin/report.sh
CRON_TZ=Asia/Tokyo
@weekly /usr/local/bin/rotate.sh
@reboot /usr/local/bin/warm-cache.sh
$ cron-twinread --crontab crontab.txt --from 2026-12-01T00:00:00Z
cron-twinread 0.3.1  from Tue 2026-12-01 00:00 UTC  5 runs each
read by: croniter 7.0.0, apscheduler 3.11.3, celery 5.7.0, cron-parser 5.10.7, croner 11.1.0, cron 4.4.2
skipped: none

line 3: SAME  0 3 * * *
     Tue 2026-12-01 03:00, Wed 2026-12-02 03:00, Thu 2026-12-03 03:00, ...

line 4: DIFF  0 0 1 * MON  2 different readings
  A  croniter, cron-parser, croner, cron
     Mon 2026-12-07 00:00, Mon 2026-12-14 00:00, Mon 2026-12-21 00:00, ...
  B  apscheduler, celery  -- skips runs A has
     Mon 2027-02-01 00:00, Mon 2027-03-01 00:00, Mon 2027-11-01 00:00, ...
     first differs at run 1: A has Mon 2026-12-07 00:00, this has Mon 2027-02-01 00:00
  note: day-of-month and day-of-week are both restricted: classic cron runs when either matches, some libraries need both

line 6: DIFF  @weekly (0 0 * * 0)  CRON_TZ=Asia/Tokyo  2 different readings
  A  croniter, celery, cron-parser, croner, cron
     Sun 2026-12-06 00:00+09:00, Sun 2026-12-13 00:00+09:00, Sun 2026-12-20 00:00+09:00, ...
  B  apscheduler  -- runs at different times
     Mon 2026-12-07 00:00+09:00, Mon 2026-12-14 00:00+09:00, Mon 2026-12-21 00:00+09:00, ...
     first differs at run 1: A has Sun 2026-12-06 00:00+09:00, this has Mon 2026-12-07 00:00+09:00
  note: day-of-week uses numbers: classic cron reads 0 and 7 as Sunday, some libraries count from Monday or reject 7

2 of 3 expressions read differently.
Read 3 schedules; skipped 4 lines (1 comment, 2 environment, 1 @reboot).
@reboot has no fixed time, so it is not compared: line 7.
```

This exits with code 1, because two schedules are read differently. `--crontab -` reads stdin:

```console
$ cat crontab.txt | cron-twinread --crontab - --from 2026-12-01T00:00:00Z
```

The tool only reads the file or stdin you give it. It never runs a command from it and never looks for the system's own crontabs. To check yours, save the output of `crontab -l` to a file first.

- **Commands are not printed**, because they can contain passwords; the report gives line numbers instead. `--show-commands` adds them, so do not use it where the output is kept or shared, such as a CI log.
- **Time zones:** `CRON_TZ=` sets the time zone of the lines below it, until the next `CRON_TZ=`. Lines without one, or below an empty `CRON_TZ=`, use `--tz`. `TZ=` only changes the environment of the commands, not when they run, so it does not affect the report. `CRON_TZ=` is a feature of cronie (Fedora, RHEL); check that your cron supports it. A `--from` without an offset is always read in `--tz`.
- **@ names:** `@hourly`, `@daily`, `@midnight`, `@weekly`, `@monthly`, `@yearly` and `@annually` are replaced by their five fields before the comparison, and the report shows both. `@reboot` has no fixed time, so it is listed as skipped.
- **Malformed lines**, such as one with fewer than five fields or without a command, are listed on stderr with their line number and the reason. The other lines are still compared, and the exit code is 3.
- **A file without any schedule** to compare is an error with exit code 3, not a pass.

`/etc/crontab` and the files in `/etc/cron.d` have a user name before the command. Add `--system` for those:

```console
$ cat system.txt
0 3 * * * root /usr/local/bin/backup.sh
$ cron-twinread --crontab system.txt --system --from 2026-12-01T00:00:00Z
cron-twinread 0.3.1  from Tue 2026-12-01 00:00 UTC  5 runs each
read by: croniter 7.0.0, apscheduler 3.11.3, celery 5.7.0, cron-parser 5.10.7, croner 11.1.0, cron 4.4.2
skipped: none

line 1: SAME  0 3 * * *
     Tue 2026-12-01 03:00, Wed 2026-12-02 03:00, Thu 2026-12-03 03:00, ...

0 of 1 expressions read differently.
Read 1 schedule; skipped 0 lines.
```

Without `--system`, a file that looks like this format only gets a warning on stderr; the tool does not guess.

## Install

Requires Python 3.11 or newer. Comparing the Node libraries also requires Node.js 18 or newer. `--install-js` requires npm and network access; the Python-only comparison does not. If `uv tool install` warns that its bin directory is not on `PATH`, run `uv tool update-shell` and start a new shell.

```console
$ uv tool install cron-twinread      # or: pip install cron-twinread, or run with uvx
$ cron-twinread --install-js         # optional, once: adds the Node libraries
```

The three Python libraries are installed with the package. For the Node libraries, `cron-twinread` searches `node_modules` from the current directory upward through its ancestors, then looks in a cache that `--install-js` fills. That command runs `npm install --ignore-scripts` with pinned versions into `$XDG_CACHE_HOME/cron-twinread/node` (default `~/.cache/cron-twinread/node`), and prints the exact command first. Without Node, the Node libraries are listed as skipped and the Python ones are still compared.

Only cron-parser 5.x is supported. If the search finds cron-parser 4.x in your project or an ancestor directory, it is listed as skipped with an unsupported-version reason; the cached 5.x does not override it. Run from a directory outside that project to use the cached 5.x. This avoids reporting a 4.x API mismatch as a cron-expression difference.

In Windows `cmd.exe`, use double quotes around expressions instead of the single quotes shown in these Unix shell examples. The Windows `--install-js` flow has not been verified.

If the three Node libraries are missing, the report shows one install hint:

```text
skipped: cron-parser, croner, cron — not installed; run: cron-twinread --install-js
```

## Usage

```text
cron-twinread [EXPR ...] [--file PATH] [--from ISO8601] [--tz NAME] [--count N] [--libs LIST] [--json] [--install-js] [--version]
cron-twinread --install-js
cron-twinread --crontab PATH [--system] [--show-commands] [OPTION ...]
```

| Option | Meaning |
|---|---|
| `EXPR ...` | Cron expressions to compare; at least one expression must come from arguments or `--file`, unless `--crontab` is given or `--install-js` is used alone. |
| `--file PATH` | Read one expression per nonblank line, stripping surrounding whitespace. `--file -` reads stdin. File expressions follow positional expressions in the report. |
| `--crontab PATH` | Read the schedules of a crontab file and report them by line number; see [Check a crontab file](#check-a-crontab-file). `--crontab -` reads stdin. Cannot be combined with `EXPR` or `--file`. Not in 0.3.1. |
| `--system` | The `--crontab` file is in the `/etc/crontab` format, with a user name before the command. |
| `--show-commands` | Include the commands of the `--crontab` file in the report (and the user names, with `--system`). They can contain passwords. |
| `--from ISO8601` | Start instant. Defaults to now (UTC, rounded down to the minute). A timestamp without an offset is read in `--tz`. A timestamp without an offset in a DST gap exits with code 3; a repeated local time uses its first occurrence. Supported UTC years are 0002–9993 so the five-year search stays within the datetime range. |
| `--tz NAME` | IANA time zone the schedule runs in. Default `UTC`. The name must be recognized by Python's `zoneinfo` and, when Node is installed, Node's `Intl`. Fractional-hour offsets such as `Asia/Kolkata` (+05:30), `Asia/Kathmandu` (+05:45) and `Australia/Lord_Howe` (+10:30/+11:00) are supported. |
| `--count N` | Runs to compute and list per library, 1 to 20. Default 5. If they are all the same, the next 35 days are checked too; see [What SAME means](#what-same-means). A library lists fewer when it has no more within five years of the start. |
| `--libs LIST` | Comma-separated subset of `croniter,apscheduler,celery,cron-parser,croner,cron`. Defaults to all six. Names are case-sensitive; spaces around them and repeated names are ignored, and the report always uses this order. |
| `--json` | Machine-readable, indented UTF-8 report: every run, every error message, the first difference and a difference type per group. An expression that only differs after the listed runs also has `later_diff`, with the first date that differs, and one that looks the same has `not_compared` if a library could not be checked for the 35 days (neither is in 0.3.1). Non-ASCII text is emitted directly; `summary.exit_code` matches the process exit code. With `--crontab`, each expression also has `line`, `source` (the schedule as written) and `tz`; `summary` has `schedules`, `skipped_lines` and `malformed_lines`; and `crontab` has the details. |
| `--install-js` | Install the pinned Node libraries into the cache using npm. Can be run without an expression; with expressions, it installs first and then compares. The npm command and its output go to stderr. |
| `--version` | Print `cron-twinread 0.3.1` and exit. |
| `-h`, `--help` | Show usage and option descriptions. |

For a saved list or a pipeline, use `cron-twinread --file schedules.txt` or
`cat schedules.txt | cron-twinread --file -`. Blank lines are ignored. Missing
files, invalid library names, invalid time zones, invalid `--from` values, and a
`--count` outside 1 to 20 produce a one-line `cron-twinread: error: …` message on
stderr with exit code 3. Unknown options, a missing option value, a `--count` that
is not an integer, a run without any expression, and `--crontab` combined with `EXPR` or
`--file` also print usage. `--libs` accepts
`croniter,apscheduler,celery,cron-parser,croner,cron`; an unknown name reports that name and the available choices.

Runs are compared as UTC instants and shown in `--tz`. Library versions are printed every time, because an upgrade can change the result. A library that rejects an expression counts as one more reading, so if all six reject it, they agree.

The report also keeps the local offset across year boundaries: a Sydney midnight run on 2027-01-01 appears as `2027-01-01T00:00:00+11:00` in JSON, although its UTC instant is 2026-12-31T13:00:00Z. Southern Hemisphere DST changes occur in October and April; during Sydney's repeated April hour, libraries may report different numbers of runs. Lord Howe changes its offset by 30 minutes, so a skipped or repeated interval there is 30 minutes rather than an hour.

| Exit code | Meaning |
|---|---|
| 0 | At least two libraries ran, and every expression got one reading, also in the [35 days](#what-same-means) after the start, except for libraries listed as not compared; also `--help`, `--version`, and a successful `--install-js` without expressions |
| 1 | At least one expression was read differently, in the first runs or in the 35 days after the start |
| 2 | Fewer than two libraries were available; text output says `INCONCLUSIVE`, and JSON `expressions` is empty (`summary.expressions` still counts the inputs) |
| 3 | Bad arguments, or `--install-js` failed; with `--crontab`, also a malformed line (the other lines are still reported), an unknown `CRON_TZ`, or no schedule at all |

## Agent skill

[`skills/cron-twinread/SKILL.md`](skills/cron-twinread/SKILL.md) tells a coding agent when to run this, for example before moving a schedule between libraries, and how to read the result.

## Development

Install Python development dependencies from the `dev` dependency group (requires pip 25.1 or newer):

```console
$ pip install -e . --group dev
```

Install the Node parsers used by the full test suite, then run pytest:

```console
$ npm ci --prefix tests --ignore-scripts
$ python -m pytest
```

## Not covered

Kubernetes CronJob, GitHub Actions `schedule`, systemd timers and Vixie cron itself are not compared: there is no local way to ask their schedulers for the next run. node-schedule (which bundles cron-parser 4.x) and node-cron are not in this version.

## License

MIT
