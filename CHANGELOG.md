# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-11-30

### Added

- `ingest` command that records JUnit XML results with commit, branch and run ID.
- `report` command with text, Markdown and JSON output and `--fail-on`.
- `show` command for the run history of a single test.
- `rerun` command that runs a test command several times to confirm flakiness.
- `prune` command to drop old runs.
- Detection of `flaky`, `suspect` and `failing` tests.
- Support for Surefire/Gradle `flakyFailure` and `flakyError` elements.
- GitHub Action with history caching, job summary and pull request comments.
