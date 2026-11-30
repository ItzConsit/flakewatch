# flakewatch

[![CI](https://github.com/ItzConsit/flakewatch/actions/workflows/ci.yml/badge.svg)](https://github.com/ItzConsit/flakewatch/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Find flaky tests by tracking test results across CI runs.

flakewatch reads the JUnit XML reports your test runner already writes, keeps a
small history in a SQLite file and tells you which tests pass and fail without
a code change. It works with any language and any CI system, has no runtime
dependencies and comes with a GitHub Action.

```
$ flakewatch report
30 runs, 6 tests: 3 flaky, 0 suspect, 1 failing

VERDICT    FAIL   FLIP   RUNS  SINCE    TEST
flaky       27%    41%     30  656412a  tests.ws.test_notifications::test_reconnect_after_timeout
flaky       10%    21%     30  1b2ed40  tests.test_cache::test_ttl_expiry
flaky        7%     7%     30  e14b019  tests.api.test_orders::test_cancel_order
failing     10%     3%     30  -        tests.db.test_migrations::test_upgrade_head
```

## Why

A flaky test fails once, someone clicks "re-run", it passes, and nobody writes
it down. After a few months the team re-runs every red build by reflex and real
failures slip through. Most CI systems only show the latest result, so the
pattern stays invisible.

flakewatch keeps the history and points at the tests that cause it, together
with the commit where the problem first showed up.

## Installation

```bash
pip install flakewatch
```

Until the first release is on PyPI, install from GitHub:

```bash
pip install git+https://github.com/ItzConsit/flakewatch.git
```

## Quick start

1. Make your test runner write JUnit XML (see
   [examples/test-runners.md](examples/test-runners.md) for Jest, Go, Maven
   and others):

   ```bash
   pytest --junitxml=reports/junit.xml
   ```

2. Record the result after every CI run:

   ```bash
   flakewatch ingest reports/junit.xml
   ```

   Commit, branch and run ID are detected from GitHub Actions, GitLab CI,
   Buildkite, CircleCI or the local git checkout. You can also pass them with
   `--commit`, `--branch` and `--run-id`.

3. Look at the result:

   ```bash
   flakewatch report
   flakewatch report --format markdown --output flaky.md
   flakewatch report --fail-on flaky     # exit code 1 if flaky tests are found
   ```

The history lives in `.flakewatch/history.db`. In CI it has to be kept between
runs with the cache of your CI system; the GitHub Action does that for you.

## GitHub Action

```yaml
- name: Run tests
  run: pytest --junitxml=reports/junit.xml

- name: Track flaky tests
  if: always()
  uses: ItzConsit/flakewatch@v0
  with:
    junit-path: reports/junit.xml
    comment: "true"   # post the report on pull requests
```

The action restores the history from the Actions cache, records the run,
writes the report to the job summary, saves the history again and optionally
comments on the pull request. The comment is updated instead of duplicated, and
it is only created once there is something to report.

The job needs `actions: write` to save the cache and `pull-requests: write` for
comments. A complete workflow is in
[examples/github-actions.yml](examples/github-actions.yml).

| Input | Default | Description |
|---|---|---|
| `junit-path` | (required) | JUnit XML files, directories or glob patterns, one per line |
| `db-path` | `.flakewatch/history.db` | Location of the history database |
| `cache-key` | `flakewatch` | Cache prefix. Use a different value per matrix leg |
| `branch` | all branches | Only analyze runs from this branch |
| `window` | `200` | Number of recent runs to analyze |
| `min-runs` | `3` | Runs needed before a test can be marked `suspect` |
| `fail-on` | `never` | `flaky` or `suspect` to fail the step |
| `summary` | `true` | Add the report to the job summary |
| `comment` | `false` | Comment on pull requests |
| `python-version` | `3.12` | Python used to run flakewatch |

Outputs: `flaky-count`, `suspect-count`, `failing-count`, `report-path`.

> **Matrix builds:** every leg of a matrix shares the same cache key by
> default, so only one leg would keep its history. Give each leg its own key,
> for example `cache-key: flakewatch-${{ matrix.os }}`.

## How tests are classified

| Verdict | Meaning |
|---|---|
| **flaky** | The test passed and failed on the **same commit**, or the runner reported that it only passed after a retry (`<flakyFailure>` in Surefire and Gradle). This is hard evidence: the code did not change, the outcome did. |
| **suspect** | No same-commit evidence, but the test failed in **two or more separate episodes** with passing runs in between. A real regression usually shows up as one block of failures that ends with a fix; repeated isolated failures are the typical pattern of a flaky test. |
| **failing** | The most recent runs all failed. That is a broken test, not a flaky one, and your normal CI already shows it. |
| **stable** | Everything else. Hidden from the report unless you pass `--all`. |

Skipped runs are ignored. Within each verdict, tests are ranked by how often
their outcome changes between consecutive runs (flip rate) and how close their
failure rate is to 50%.

The cheapest source of same-commit evidence is the "Re-run failed jobs" button:
every re-run of the same commit is recorded as a separate run, so a test that
fails first and passes on the re-run is marked `flaky` immediately.

## Confirming a suspicion locally

`flakewatch rerun` runs a test command several times and reports every test
with mixed results. `{junit}` is replaced with the path where each attempt
writes its report:

```bash
flakewatch rerun -n 20 -- pytest tests/test_cache.py --junitxml={junit}
flakewatch rerun -n 10 -- npx vitest run --reporter=junit --outputFile={junit}
flakewatch rerun -n 10 -- gotestsum --junitfile {junit} -- ./internal/cache/...
```

Use `--db :memory:` if you do not want to keep the results. Rerun results are
stored separately and do not show up in `flakewatch report` unless you pass
`--include-reruns`.

## Commands

| Command | Description |
|---|---|
| `flakewatch ingest PATH...` | Record the results of one run. Accepts files, directories and glob patterns. A run ID that is already recorded is skipped, so retried CI steps do not count twice. |
| `flakewatch report` | Analyze the history. Options: `--format text\|markdown\|json`, `--output`, `--append`, `--branch`, `--window`, `--min-runs`, `--limit`, `--all`, `--fail-on`. |
| `flakewatch show TEST` | Show the run history of all tests whose ID contains `TEST`. |
| `flakewatch rerun -n N -- CMD` | Run a test command N times and report tests with mixed results. |
| `flakewatch prune --older-than DAYS` | Delete runs older than DAYS (default 90). |

All commands accept `--db PATH`; the default can also be set with the
`FLAKEWATCH_DB` environment variable. Run `flakewatch COMMAND --help` for all
options.

```
$ flakewatch show ttl_expiry
tests.test_cache::test_ttl_expiry
  ✓✓✓✓✓✓✗✓✓✓✓✓✓✓✓✓✓✓✓✗✓✓✓✓✓✗✓✓✓✓
  2026-11-28T09:12:44+00:00  a5e333c  passed
  ...
```

## Other CI systems

flakewatch only needs a place to keep `.flakewatch/history.db` between runs.
For GitLab CI that is the job cache, see
[examples/gitlab-ci.yml](examples/gitlab-ci.yml). Jenkins, Buildkite and
CircleCI work the same way with their cache or artifact storage, or with the
database on a shared volume.

## Limitations

- Test identity is `classname::name` from the report. If your runner changes
  how it names tests, the history starts over for the renamed tests.
- The history is a single SQLite file. Parallel jobs that write to separate
  copies of it do not merge; use one cache key per job or collect all reports
  in one job before ingesting.
- Tests that never ran on the same commit twice can only be marked `suspect`,
  not `flaky`. Re-runs or `flakewatch rerun` turn a suspicion into evidence.

## Contributing

Issues and pull requests are welcome, see [CONTRIBUTING.md](CONTRIBUTING.md).
Reports that are not parsed correctly are especially helpful.

## License

[MIT](LICENSE)
