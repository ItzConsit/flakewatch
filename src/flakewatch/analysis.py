"""Classification of tests based on their run history.

Every test ends up in one of four buckets:

``flaky``
    Hard evidence: the test both passed and failed on the same commit, or the
    test runner reported that it only passed after a retry.
``suspect``
    No same-commit evidence, but the test failed in two or more separate
    episodes with passing runs in between. Real regressions usually show up as
    one block of failures that ends with a fix; repeated isolated failures are
    the typical shape of a flaky test.
``failing``
    The most recent runs all failed. That is a broken test, not a flaky one.
``stable``
    Everything else.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from itertools import pairwise
from typing import Iterable, Optional

from flakewatch.junit import ERROR, FAILED, PASSED, RETRIED
from flakewatch.store import Observation

FLAKY = "flaky"
SUSPECT = "suspect"
FAILING = "failing"
STABLE = "stable"

VERDICT_ORDER = {FLAKY: 0, SUSPECT: 1, FAILING: 2, STABLE: 3}

_PASS = "pass"
_FAIL = "fail"


@dataclass
class TestStats:
    test_id: str
    verdict: str
    runs: int
    passed: int
    failed: int
    retried: int
    skipped: int
    fail_rate: float
    flip_rate: float
    score: float
    failure_episodes: int
    conflicting_commits: list[str] = field(default_factory=list)
    first_seen_commit: Optional[str] = None
    first_seen_at: Optional[str] = None
    last_status: Optional[str] = None
    last_failure: Optional[str] = None

    __test__ = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Thresholds:
    min_runs: int = 3
    """Runs needed before a test can be marked ``suspect``."""
    min_episodes: int = 2
    """Separate failure episodes needed for ``suspect``."""
    failing_streak: int = 3
    """Consecutive failures at the end of the history that mean ``failing``."""


def _outcome(status: str) -> Optional[str]:
    if status in (PASSED, RETRIED):
        return _PASS
    if status in (FAILED, ERROR):
        return _FAIL
    return None  # skipped or unknown


def analyze_test(
    test_id: str, observations: list[Observation], thresholds: Thresholds = Thresholds()
) -> Optional[TestStats]:
    considered = [(obs, _outcome(obs.status)) for obs in observations]
    considered = [(obs, out) for obs, out in considered if out is not None]
    skipped = len(observations) - len(considered)
    if not considered:
        return None

    outcomes = [out for _, out in considered]
    runs = len(outcomes)
    failed = outcomes.count(_FAIL)
    passed = runs - failed
    retried = sum(1 for obs, _ in considered if obs.status == RETRIED)

    flips = sum(1 for a, b in pairwise(outcomes) if a != b)
    flip_rate = flips / (runs - 1) if runs > 1 else 0.0
    fail_rate = failed / runs

    episodes = 0
    previous = None
    for out in outcomes:
        if out == _FAIL and previous != _FAIL:
            episodes += 1
        previous = out

    by_commit: dict[str, set[str]] = {}
    for obs, out in considered:
        if obs.commit:
            by_commit.setdefault(obs.commit, set()).add(out)
    conflicting = [c for c, outs in by_commit.items() if len(outs) > 1]

    # Flaky evidence takes precedence unless the test is now plainly broken.
    tail = outcomes[-thresholds.failing_streak :]
    recently_broken = all(out == _FAIL for out in tail)
    tail_commits = {obs.commit for obs, _ in considered[-len(tail) :] if obs.commit}
    tail_has_conflict = any(c in tail_commits for c in conflicting)

    if recently_broken and not tail_has_conflict:
        verdict = FAILING
    elif conflicting or retried:
        verdict = FLAKY
    elif runs >= thresholds.min_runs and episodes >= thresholds.min_episodes:
        verdict = SUSPECT
    else:
        verdict = STABLE

    first_obs = _first_evidence(considered, set(conflicting))
    if first_obs is None and verdict == SUSPECT:
        first_obs = _first_failure_after_pass(considered)

    last_failure = next(
        (
            obs.message
            for obs, out in reversed(considered)
            if (out == _FAIL or obs.status == RETRIED) and obs.message
        ),
        None,
    )

    # Ranking score in [0, 1]: how often the outcome changes, and how close the
    # failure rate is to a coin flip.
    score = 0.6 * flip_rate + 0.4 * (4 * fail_rate * (1 - fail_rate))
    if verdict == FLAKY:
        score = max(score, 0.5)

    return TestStats(
        test_id=test_id,
        verdict=verdict,
        runs=runs,
        passed=passed,
        failed=failed,
        retried=retried,
        skipped=skipped,
        fail_rate=round(fail_rate, 4),
        flip_rate=round(flip_rate, 4),
        score=round(min(score, 1.0), 4),
        failure_episodes=episodes,
        conflicting_commits=conflicting,
        first_seen_commit=first_obs.commit if first_obs else None,
        first_seen_at=first_obs.started_at if first_obs else None,
        last_status=observations[-1].status,
        last_failure=last_failure,
    )


def _first_evidence(considered, conflicting: set[str]) -> Optional[Observation]:
    for obs, _ in considered:
        if obs.status == RETRIED or (obs.commit and obs.commit in conflicting):
            return obs
    return None


def _first_failure_after_pass(considered) -> Optional[Observation]:
    seen_pass = False
    for obs, out in considered:
        if out == _PASS:
            seen_pass = True
        elif seen_pass:
            return obs
    return None


def analyze(
    history: dict[str, list[Observation]], thresholds: Thresholds = Thresholds()
) -> list[TestStats]:
    stats = [analyze_test(test_id, obs, thresholds) for test_id, obs in history.items()]
    return sort_stats(s for s in stats if s is not None)


def sort_stats(stats: Iterable[TestStats]) -> list[TestStats]:
    return sorted(
        stats,
        key=lambda s: (VERDICT_ORDER[s.verdict], -s.score, -s.failed, s.test_id),
    )
