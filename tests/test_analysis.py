from flakewatch.analysis import (
    FAILING,
    FLAKY,
    STABLE,
    SUSPECT,
    Thresholds,
    analyze,
    analyze_test,
)
from flakewatch.store import Observation

STATUS = {"P": "passed", "F": "failed", "E": "error", "S": "skipped", "R": "retried"}


def make(pattern, commits=None):
    """Build observations from a pattern like "PPFP".

    Each run gets its own commit unless ``commits`` is given.
    """
    observations = []
    for i, ch in enumerate(pattern):
        commit = commits[i] if commits else f"c{i:03d}"
        observations.append(
            Observation(
                run_id=i + 1,
                commit=commit,
                branch="main",
                source="ci",
                started_at=f"2026-01-01T00:{i:02d}:00+00:00",
                status=STATUS[ch],
                message="boom" if ch in "FE" else None,
            )
        )
    return observations


def verdict(pattern, commits=None, **kw):
    return analyze_test("t", make(pattern, commits), Thresholds(**kw)).verdict


def test_always_passing_is_stable():
    stats = analyze_test("t", make("PPPPP"))
    assert stats.verdict == STABLE
    assert stats.fail_rate == 0
    assert stats.flip_rate == 0
    assert stats.score == 0


def test_pass_and_fail_on_same_commit_is_flaky():
    stats = analyze_test("t", make("PFP", commits=["a", "a", "b"]))
    assert stats.verdict == FLAKY
    assert stats.conflicting_commits == ["a"]
    assert stats.first_seen_commit == "a"


def test_same_commit_evidence_needs_no_minimum_runs():
    assert verdict("FP", commits=["a", "a"], min_runs=10) == FLAKY


def test_retried_pass_is_flaky():
    stats = analyze_test("t", make("PPRP"))
    assert stats.verdict == FLAKY
    assert stats.retried == 1
    assert stats.failed == 0
    assert stats.first_seen_commit == "c002"


def test_repeated_isolated_failures_are_suspect():
    stats = analyze_test("t", make("PPFPPPFPP"))
    assert stats.verdict == SUSPECT
    assert stats.failure_episodes == 2
    assert stats.first_seen_commit == "c002"
    assert stats.last_failure == "boom"


def test_single_regression_that_got_fixed_is_stable():
    assert verdict("PPFFFPPP") == STABLE


def test_suspect_respects_min_runs():
    assert verdict("FPF", min_runs=5) == STABLE
    assert verdict("FPFP", min_runs=3) == SUSPECT


def test_recent_failures_mean_failing():
    assert verdict("PPPFFF") == FAILING
    assert verdict("F") == FAILING


def test_failing_beats_old_flaky_history():
    commits = ["a", "a", "b", "c", "d"]
    assert verdict("PFFFF", commits=commits) == FAILING


def test_flaky_on_recent_commit_is_not_failing():
    # All recent runs failed, but the same commit also passed before.
    assert verdict("PFFF", commits=["y", "y", "y", "y"]) == FLAKY


def test_skipped_runs_are_ignored():
    stats = analyze_test("t", make("SSPSP"))
    assert stats.runs == 2
    assert stats.skipped == 3
    assert stats.verdict == STABLE


def test_only_skipped_runs_are_dropped():
    assert analyze_test("t", make("SSS")) is None


def test_errors_count_as_failures():
    stats = analyze_test("t", make("PE", commits=["a", "a"]))
    assert stats.verdict == FLAKY
    assert stats.failed == 1


def test_sorting_puts_flaky_first():
    history = {
        "stable": make("PPPP"),
        "suspect": make("PFPPFP"),
        "flaky": make("PF", commits=["a", "a"]),
        "failing": make("PFFF"),
    }
    order = [s.test_id for s in analyze(history)]
    assert order == ["flaky", "suspect", "failing", "stable"]
