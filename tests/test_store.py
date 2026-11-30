import sqlite3

import pytest

from flakewatch.junit import TestResult
from flakewatch.store import Store, StoreError


def results(*pairs):
    return [TestResult(test_id=t, status=s) for t, s in pairs]


def test_add_and_read_history(tmp_path):
    with Store(tmp_path / "sub" / "h.db") as store:
        r1 = store.add_run(
            results(("a", "passed"), ("b", "failed")),
            commit="c1",
            started_at="2026-01-01T00:00:00+00:00",
        )
        r2 = store.add_run(
            results(("a", "failed")), commit="c2", started_at="2026-01-02T00:00:00+00:00"
        )
        ids = store.run_ids()
        assert ids == [r1, r2]
        history = store.history(ids)
        assert [o.status for o in history["a"]] == ["passed", "failed"]
        assert [o.commit for o in history["a"]] == ["c1", "c2"]
        assert len(history["b"]) == 1
        assert store.counts() == {"runs": 2, "results": 3, "tests": 2}


def test_window_keeps_latest_runs():
    with Store(":memory:") as store:
        for day in range(1, 6):
            store.add_run(results(("a", "passed")), started_at=f"2026-01-0{day}T00:00:00+00:00")
        ids = store.run_ids(window=2)
        assert len(ids) == 2
        history = store.history(ids)
        assert [o.started_at[:10] for o in history["a"]] == ["2026-01-04", "2026-01-05"]


def test_branch_filter_and_reruns():
    with Store(":memory:") as store:
        store.add_run(results(("a", "passed")), branch="main")
        store.add_run(results(("a", "passed")), branch="feature")
        store.add_run(results(("a", "passed")), branch="main", source="rerun")
        assert len(store.run_ids(branch="main")) == 1
        assert len(store.run_ids(branch="main", include_reruns=True)) == 2
        assert len(store.run_ids()) == 2


def test_external_id_is_unique():
    with Store(":memory:") as store:
        store.add_run(results(("a", "passed")), external_id="run-1")
        assert store.has_run("run-1")
        assert not store.has_run("run-2")
        with pytest.raises(sqlite3.IntegrityError):
            store.add_run(results(("a", "passed")), external_id="run-1")


def test_test_filter_escapes_wildcards():
    with Store(":memory:") as store:
        store.add_run(results(("test_a_b", "passed"), ("testXaYb", "passed")))
        history = store.history(store.run_ids(), test_filter="_a_")
        assert list(history) == ["test_a_b"]


def test_prune_removes_old_runs_and_results():
    with Store(":memory:") as store:
        store.add_run(results(("a", "passed")), started_at="2020-01-01T00:00:00+00:00")
        store.add_run(results(("a", "passed")), started_at="2030-01-01T00:00:00+00:00")
        assert store.prune("2025-01-01T00:00:00+00:00") == 1
        assert store.counts() == {"runs": 1, "results": 1, "tests": 1}


def test_newer_schema_is_rejected(tmp_path):
    path = tmp_path / "h.db"
    Store(path).close()
    conn = sqlite3.connect(path)
    conn.execute("UPDATE meta SET value = '999' WHERE key = 'schema_version'")
    conn.commit()
    conn.close()
    with pytest.raises(StoreError):
        Store(path)
