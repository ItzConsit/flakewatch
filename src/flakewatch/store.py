"""SQLite-backed history of test runs."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional, Sequence

from flakewatch.junit import TestResult

SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    external_id TEXT UNIQUE,
    commit_sha  TEXT,
    branch      TEXT,
    source      TEXT NOT NULL DEFAULT 'ci',
    started_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS results (
    run_id   INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    test_id  TEXT NOT NULL,
    status   TEXT NOT NULL,
    duration REAL NOT NULL DEFAULT 0,
    message  TEXT
);

CREATE INDEX IF NOT EXISTS idx_results_run  ON results(run_id);
CREATE INDEX IF NOT EXISTS idx_results_test ON results(test_id);
CREATE INDEX IF NOT EXISTS idx_runs_started ON runs(started_at);
"""


@dataclass(frozen=True)
class Observation:
    """One result of one test in one run."""

    run_id: int
    commit: Optional[str]
    branch: Optional[str]
    source: str
    started_at: str
    status: str
    message: Optional[str]


class StoreError(RuntimeError):
    pass


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Store:
    def __init__(self, path: str | Path):
        path = str(path)
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        try:
            self.conn.executescript(_SCHEMA)
            self._check_version()
        except Exception:
            self.conn.close()
            raise

    def _check_version(self) -> None:
        row = self.conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        if row is None:
            with self.conn:
                self.conn.execute(
                    "INSERT INTO meta (key, value) VALUES ('schema_version', ?)",
                    (str(SCHEMA_VERSION),),
                )
        elif int(row["value"]) > SCHEMA_VERSION:
            raise StoreError(
                f"database was written by a newer flakewatch "
                f"(schema {row['value']}, this version supports {SCHEMA_VERSION})"
            )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- writing ------------------------------------------------------------

    def has_run(self, external_id: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM runs WHERE external_id = ?", (external_id,)
        ).fetchone()
        return row is not None

    def add_run(
        self,
        results: Iterable[TestResult],
        *,
        commit: Optional[str] = None,
        branch: Optional[str] = None,
        external_id: Optional[str] = None,
        source: str = "ci",
        started_at: Optional[str] = None,
    ) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO runs (external_id, commit_sha, branch, source, started_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (external_id, commit, branch, source, started_at or utcnow()),
            )
            run_id = int(cur.lastrowid)
            self.conn.executemany(
                "INSERT INTO results (run_id, test_id, status, duration, message) "
                "VALUES (?, ?, ?, ?, ?)",
                ((run_id, r.test_id, r.status, r.duration, r.message) for r in results),
            )
        return run_id

    def prune(self, before: str) -> int:
        """Delete runs that started before the given ISO timestamp."""
        with self.conn:
            cur = self.conn.execute("DELETE FROM runs WHERE started_at < ?", (before,))
        self.conn.execute("VACUUM")
        return cur.rowcount

    # -- reading ------------------------------------------------------------

    def run_ids(
        self,
        *,
        branch: Optional[str] = None,
        window: Optional[int] = None,
        include_reruns: bool = False,
    ) -> list[int]:
        """IDs of the most recent runs, oldest first."""
        clauses, params = [], []
        if branch:
            clauses.append("branch = ?")
            params.append(branch)
        if not include_reruns:
            clauses.append("source = 'ci'")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        limit = ""
        if window:
            limit = "LIMIT ?"
            params.append(window)
        rows = self.conn.execute(
            f"SELECT id FROM runs {where} ORDER BY started_at DESC, id DESC {limit}",
            params,
        ).fetchall()
        return [row["id"] for row in reversed(rows)]

    def history(
        self, run_ids: Sequence[int], test_filter: Optional[str] = None
    ) -> dict[str, list[Observation]]:
        """Observations per test for the given runs, in chronological order."""
        history: dict[str, list[Observation]] = {}
        if not run_ids:
            return history
        # Use a temporary table instead of a huge IN (...) list.
        self.conn.execute("CREATE TEMP TABLE IF NOT EXISTS _sel (id INTEGER PRIMARY KEY)")
        self.conn.execute("DELETE FROM _sel")
        self.conn.executemany("INSERT INTO _sel (id) VALUES (?)", ((i,) for i in run_ids))
        sql = (
            "SELECT r.test_id, r.status, r.message, ru.id AS run_id, ru.commit_sha, "
            "       ru.branch, ru.source, ru.started_at "
            "FROM results r JOIN runs ru ON ru.id = r.run_id "
            "JOIN _sel s ON s.id = ru.id "
        )
        params: list[object] = []
        if test_filter:
            sql += "WHERE r.test_id LIKE ? ESCAPE '\\' "
            escaped = test_filter.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            params.append(f"%{escaped}%")
        sql += "ORDER BY ru.started_at, ru.id, r.rowid"
        for row in self.conn.execute(sql, params):
            history.setdefault(row["test_id"], []).append(
                Observation(
                    run_id=row["run_id"],
                    commit=row["commit_sha"],
                    branch=row["branch"],
                    source=row["source"],
                    started_at=row["started_at"],
                    status=row["status"],
                    message=row["message"],
                )
            )
        return history

    def counts(self) -> dict[str, int]:
        runs = self.conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        results = self.conn.execute("SELECT COUNT(*) FROM results").fetchone()[0]
        tests = self.conn.execute("SELECT COUNT(DISTINCT test_id) FROM results").fetchone()[0]
        return {"runs": runs, "results": results, "tests": tests}
