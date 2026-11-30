# Contributing

Thanks for taking the time to contribute. Bug reports, JUnit files that are not
parsed correctly and pull requests are all welcome.

## Development setup

```bash
git clone https://github.com/ItzConsit/flakewatch.git
cd flakewatch
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

Run the checks before opening a pull request:

```bash
pytest
ruff check .
ruff format .
```

## Guidelines

- flakewatch has no runtime dependencies. Please keep it that way; the standard
  library covers XML parsing, SQLite and the CLI.
- Python 3.10 is the oldest supported version.
- New behaviour needs a test. For parser changes, add a small anonymized report
  to `tests/fixtures/`.
- Changes to the database schema need a migration and a bump of
  `SCHEMA_VERSION` in `store.py`, because users keep their history across
  upgrades.
- Add a line to the `Unreleased` section of `CHANGELOG.md`.

## Reporting a parsing problem

If a report from your test runner is not read correctly, open an issue with the
name and version of the runner and a minimal XML file that shows the problem.
Remove anything confidential from it first.
