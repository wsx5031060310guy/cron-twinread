# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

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
