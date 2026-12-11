# cron-twinread

The same cron expression can mean different things to different scheduler libraries. `cron-twinread` asks six of them, three Python and three Node, when an expression runs next. It starts them all from the same instant and lists where their answers disagree.

```console
$ uvx cron-twinread '0 0 1 * MON'
```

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

Real output, from a directory where the Node libraries are installed:

```console
$ cron-twinread '0 0 1 * MON' --from 2026-12-01T00:00:00Z
cron-twinread 0.1.0  from Tue 2026-12-01 00:00 UTC  5 runs each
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
cron-twinread 0.1.0  from Tue 2026-12-01 00:00 UTC  5 runs each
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

```console
$ cron-twinread '30 2 * * *' --tz America/New_York --from 2027-03-13T00:00:00-05:00
cron-twinread 0.1.0  from Sat 2027-03-13 00:00-05:00 America/New_York  5 runs each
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

## Install

```console
$ uv tool install cron-twinread      # or: pip install cron-twinread, or run with uvx
$ cron-twinread --install-js         # optional, once: adds the Node libraries
```

The three Python libraries are installed with the package. For the Node libraries, `cron-twinread` first looks in the current directory's `node_modules`, so the versions your project actually runs are the ones compared. If they are not there, it looks in a cache that `--install-js` fills. That command runs `npm install --ignore-scripts` with pinned versions into `$XDG_CACHE_HOME/cron-twinread/node` (default `~/.cache/cron-twinread/node`), and prints the exact command first. Without Node, the Node libraries are listed as skipped and the Python ones are still compared.

## Usage

```text
cron-twinread EXPR [EXPR ...] [--from ISO8601] [--tz NAME] [--count N] [--libs LIST] [--json] [--install-js]
```

| Option | Meaning |
|---|---|
| `--from` | Start instant. Defaults to now (UTC, rounded down to the minute). A timestamp without an offset is read in `--tz`. |
| `--tz` | IANA time zone the schedule runs in. Default `UTC`. |
| `--count` | Runs to compute per library, 1 to 20. Default 5. |
| `--libs` | Comma-separated subset of `croniter,apscheduler,celery,cron-parser,croner,cron`. |
| `--json` | Machine-readable report: every run, every error message, the first difference and a difference type per group. |

Runs are compared as UTC instants and shown in `--tz`. Library versions are printed every time, because an upgrade can change the result. A library that rejects an expression counts as one more reading, so if all six reject it, they agree.

| Exit code | Meaning |
|---|---|
| 0 | At least two libraries ran, and every expression got one reading |
| 1 | At least one expression was read differently |
| 2 | Fewer than two libraries were available |
| 3 | Bad arguments, or `--install-js` failed |

## Agent skill

[`skills/cron-twinread/SKILL.md`](skills/cron-twinread/SKILL.md) tells a coding agent when to run this, for example before moving a schedule between libraries, and how to read the result.

## Not covered

Kubernetes CronJob, GitHub Actions `schedule`, systemd timers and Vixie cron itself are not compared: there is no local way to ask their schedulers for the next run. node-schedule (which bundles cron-parser 4.x) and node-cron are not in this version.

## License

MIT
