---
name: cron-twinread
description: Compare how six Python and Node scheduler libraries read the same cron expression before migrating or sharing schedules.
---

# Cron Twinread

Use this when a schedule is written for one library but will run in another, such as moving from Airflow to Celery beat or APScheduler to BullMQ. Check expressions that restrict both day of month and day of week, use numeric weekdays, use `L`, `W`, `#`, `?`, or `@` aliases, or run near 01:00–03:00 in a time zone with daylight saving transitions.

Run `uvx cron-twinread '<expr>' --tz <IANA time zone>`. To compare Node libraries, first run `uvx cron-twinread --install-js`, or run from a project directory where those packages are installed. Use `--file PATH` to read one expression per line (`--file -` reads stdin), `--from` for a reproducible starting time, `--count` for 1–20 results (default 5), `--libs` to select libraries (default all six), and `--json` for structured output.

To check a whole crontab file, use `--crontab PATH` (`--crontab -` reads stdin) instead of `--file`, which takes bare expressions only. It needs a version newer than 0.3.1; until one is on PyPI, run `uv run cron-twinread --crontab PATH` in a checkout of the repository. Add `--system` for the `/etc/crontab` format, which has a user name before the command. Each result starts with its line number (`line` in JSON). `CRON_TZ=` sets the time zone of the lines below it, otherwise `--tz` applies; `TZ=` only affects commands. `@reboot` is skipped. Malformed lines are listed on stderr and make the exit code 3, but the other lines are still compared, so read the report too. Commands are hidden because they can contain passwords: do not add `--show-commands` unless the user asks for the commands.

The report groups identical UTC run sequences. `SAME` means all available libraries agree, including unanimous rejection. `INCONCLUSIVE` means fewer than two libraries were available; JSON `expressions` is then empty. `DIFF` lists groups in size and library order, with differences and a first differing run when runs can be compared. Check `skipped` in the text report before interpreting a result. In JSON, check `libraries[].status` for skipped libraries and `expressions[].groups[].first_diff` for the first differing run (`null` for rejection-only groups). Exit code 0 means agreement, 1 means disagreement, 2 means fewer than two available libraries, and 3 means invalid input, a crontab with a malformed line or no schedule, or JavaScript install failure.

Use the behavior of the library that actually executes the schedule as the authority. For portable expressions, prefer weekday names such as `MON-FRI`, avoid restricting day of month and weekday together, avoid weekday `7`, and avoid the daylight saving transition hour. Do not rewrite a schedule just to force all six libraries to agree.
