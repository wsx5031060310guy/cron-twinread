# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- `--crontab PATH` reads a real crontab file (`-` for stdin) and reports each schedule by line number. It skips comments, settings and `@reboot`, expands names such as `@daily`, applies `CRON_TZ=` to the lines below it, and exits with code 3 if a line is malformed or there is no schedule. `--system` reads the `/etc/crontab` format. Commands can contain passwords, so they are only printed with `--show-commands`. This needs a version newer than 0.3.1. `--file` and expressions given as arguments work as before.

### Fixed

- Libraries that agree on the first `--count` runs but differ a few days later are now reported as `DIFF`, with the first date that differs. `0 9 * * 1-6` from Tuesday 2026-12-01 was `SAME` and from Saturday 2026-12-05 `DIFF`, so a check could pass or fail depending on the day. If the first runs are all the same, the first run of each day is now compared for 35 more days, for expressions, `--file` and `--crontab`. JSON has a new `later_diff` field, only when the difference was found this way. A library that fails, times out or stops early in those days is named as `not compared after the first N runs`, also under `SAME` (`not_compared` in JSON). **An automatic check that exited with code 0 can now exit with code 1**; that is a difference it missed before. This needs a version newer than 0.3.1.
- A difference that starts before a DST change is no longer labelled `dst` just because the change is less than 26 hours away. For example, `30 2 * * 1-5` in `America/New_York` from 2026-03-06 differs on Saturday because APScheduler numbers weekdays from Monday; it is now `different_times`.
- A difference caused by the day fields is no longer labelled `dst` just because its first run falls in the repeated hour or the day after. For example, `30 1 31 * MON` in `America/New_York` from 2026-10-31 12:00 skips November's missing 31st and differs on Monday 2026-11-02 because some libraries need both day fields to match; it is now `more_runs` or `fewer_runs`.
- npm cron no longer appears to reject valid expressions, or to stop early, when `--from` is far ahead. It stops searching 8 years after today, not after the start, so `0 0 31 1 *` from 2031-12-31 lost its runs from 2035 on, and `0 0 31 * MON`, `0 0 * * 0` and `0 0 * * 7` from 2040 were listed as rejected. The 8 years now count from the search start.
- cron-parser no longer appears to reject an expression it has already found runs for. It gets stuck (`loop limit exceeded`) on the day `Australia/Lord_Howe` turns back 30 minutes, so `0 6 * * 0-7` from 2027-04-01 was listed as rejected although it has runs on April 1, 2 and 3. Those runs are now kept, as they already are for npm cron.
- The note about numeric weekdays no longer appears when only names pick the days. `0 0 * * Mon#1` and `0 0 * * Mon-Fri/2` were explained by how libraries number Sunday, although their number is an occurrence or a step.
- `--file` no longer splits one expression into two at a form feed or vertical tab. The libraries accept both between fields, so the same expression gave a different report as an argument. Only line endings separate expressions now.
- The note about `L`, `W`, `#` and `?` now also appears for six fields, and for a `?` in any field. `0 0 9 ? * MON` is rejected by npm cron because of the `?`, but only the note about the seconds field was shown; `? 9 * * *` had no note at all.
- `--file` ignores a UTF-8 byte order mark at the start. It became part of the first expression, which the Python libraries then rejected and the Node libraries accepted.
- The Node libraries no longer miss a run that is less than a millisecond after a `--from` before 1970. `* * * * * *` from `1969-12-31T23:59:57.9995Z` started at 23:59:59 instead of 23:59:58.
- A reading that runs out within the five-year search is now labelled `fewer_runs` (and the other one `more_runs`) when the runs before that match. `0 0 29 2 TUE` from 2028-02-28 runs once in APScheduler and Celery, on 2028-02-29, and also on Tuesdays in February 2029 in the others; it was `different_times`.
- Ranges that wrap around, such as `0 22-2 * * *` or `0 0 * * FRI-MON`, now have a note when the libraries differ (`wrapping_range` in JSON). croniter and Celery wrap around and the others reject them; `SAT-SUN` and `SUN-MON` depend on the first day of the week, and croniter reads `5-5` as every value.
- The note about `L`, `W`, `#` and `?` now covers every field. It was missing for `FRIW` and `JAN#1`, which some libraries accept by ignoring the end, and for six fields with seconds last, such as `0 0 15W * * 0`. It also says that some libraries ignore these after a name: APScheduler and Celery run `FRI#3` every Friday.

### Changed

- Reading schedules with Celery is much faster: the next run is found by halving the search window instead of asking about every minute. The runs are the same.
- The README, `SPEC.md` and the agent skill now cover every command-line option, default and exit code as implemented. `SPEC.md` was missing `--file`, `--version`, `--help`, `INCONCLUSIVE` and `summary.exit_code`.

## [0.3.1] - 2026-12-14

### Fixed

- A `--from` value without an offset that falls in a DST gap of `--tz` (a nonexistent local time, such as `2026-03-08T02:30` in `America/New_York`) now exits with code 3 instead of silently starting one hour later. A time in a repeated hour still uses its first occurrence.
- UTC offsets with non-zero seconds (historical local mean time, such as `+09:18:59` for `Asia/Tokyo` before 1888) are shown in full as `+HH:MM:SS` instead of being cut to `+HH:MM`.

### Changed

- `SPEC.md` is now written in English.

## [0.3.0] - 2026-12-14

### Changed

- When fewer than two libraries are available (exit code 2), the JSON report's `expressions` array is now empty instead of listing single-library readings marked `same`. `summary.expressions` still counts the inputs. This matches date-twinread and email-twinread.

## [0.2.1] - 2026-12-12

### Fixed

- Protect fuzzed cron expressions that resemble command-line options from option parsing and accidental `--install-js` execution.
- Raise the minimum APScheduler and croniter versions to versions compatible with supported Python environments and the documented DST output.
- Run CLI tests through the active Python interpreter instead of `uv run`.
- List libraries in README order in `--help`.
- Include all test fixtures and Node dependency manifests in source distributions so tests run after installation from an sdist.

### Changed

- Document the development dependency group and test setup.

## [0.2.0] - 2026-12-12

Changes since 0.1.0:

- Add `--file PATH` and `--file -` to compare saved schedules or stdin alongside positional expressions.
- Add `--version` and `summary.exit_code` to JSON reports.
- Preserve leap-day runs already found when the `cron` library cannot find a later run within its search horizon.
- Label single-library comparisons `INCONCLUSIVE` and show a concise hint when Node libraries are missing.
- Reject unsupported time zones and out-of-range start dates with clear argument errors.
- Skip unsupported cron-parser 4.x installations instead of treating their API mismatch as a schedule difference.
