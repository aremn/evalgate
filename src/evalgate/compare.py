"""Decides whether a candidate is worse than the baseline.

Trials of one case are not independent: a hard case tends to fail every time. The case is
therefore the unit of analysis, and each case is compared with itself.
"""

from dataclasses import dataclass
from enum import StrEnum

import numpy as np

from evalgate.runner import RunResult

RESAMPLES = 20_000


class Verdict(StrEnum):
    PASS = "pass"
    REGRESSION = "regression"
    INCONCLUSIVE = "inconclusive"


@dataclass(frozen=True)
class CaseChange:
    id: str
    baseline: float
    candidate: float


@dataclass(frozen=True)
class Comparison:
    verdict: Verdict
    reason: str
    difference: float
    low: float
    high: float
    p_value: float
    changes: list[CaseChange]


def compare(
    baseline: RunResult, candidate: RunResult, *, max_drop: float = 0.05, alpha: float = 0.05
) -> Comparison:
    if baseline.suite_hash != candidate.suite_hash:
        raise ValueError("The runs used different suites. Run the baseline again.")

    if [c.id for c in baseline.cases] != [c.id for c in candidate.cases]:
        raise ValueError("The runs have different cases. Run the baseline again.")

    if [len(c.trials) for c in baseline.cases] != [len(c.trials) for c in candidate.cases]:
        # With 1 trial against 5, the same agent would look worse far more often than alpha.
        raise ValueError("The runs used different numbers of trials. Run the baseline again.")

    before = {case.id: case.pass_rate for case in baseline.cases}
    changes = [CaseChange(case.id, before[case.id], case.pass_rate) for case in candidate.cases]
    differences = np.array([change.candidate - change.baseline for change in changes])
    rng = np.random.default_rng(0)  # the same two runs always get the same verdict
    p_value = drop_p_value(differences, rng)
    low, high = interval(differences, rng, alpha)

    broken = [case.id for case in candidate.cases if case.critical and case.pass_rate < 1]
    if broken:
        verdict, reason = Verdict.REGRESSION, f"critical cases failed: {', '.join(broken)}"
    elif p_value < alpha:
        verdict, reason = Verdict.REGRESSION, "the drop is larger than chance explains"
    elif low < -max_drop:
        verdict = Verdict.INCONCLUSIVE
        reason = f"a drop of more than {max_drop:.0%} cannot be ruled out, add cases or trials"
    else:
        verdict, reason = Verdict.PASS, f"a drop of more than {max_drop:.0%} is unlikely"
    return Comparison(verdict, reason, float(differences.mean()), low, high, p_value, changes)


def drop_p_value(differences: np.ndarray, rng: np.random.Generator) -> float:
    """One-sided sign-flip test.

    If the versions were equal, swapping them within a case would change nothing but the sign
    of that case's difference.
    """
    changed = differences[differences != 0]
    if changed.size == 0:
        return 1.0
    signs = rng.choice([-1.0, 1.0], size=(RESAMPLES, changed.size))
    as_low = (signs @ changed) <= changed.sum() + 1e-9
    return float((as_low.sum() + 1) / (RESAMPLES + 1))


def interval(
    differences: np.ndarray, rng: np.random.Generator, alpha: float
) -> tuple[float, float]:
    """Two-sided percentile bootstrap over cases.

    One imaginary case that broke and one that was fixed are added. Without them, a suite where
    nothing changed would give an interval of zero width, however few cases it has.
    """
    padded = np.append(differences, [-1.0, 1.0])
    picks = rng.integers(padded.size, size=(RESAMPLES, padded.size))
    means = padded[picks].mean(axis=1)
    low, high = np.quantile(means, [alpha / 2, 1 - alpha / 2])
    return float(low), float(high)
