"""Measures how often the gate is wrong, on simulated agents with a known quality.

Each case gets its own pass probability, because real suites mix easy and hard cases.
"""

import numpy as np

from evalgate.compare import Verdict, compare
from evalgate.runner import CaseResult, RunResult, Trial

SIMULATIONS = 300
PASSED, FAILED = Trial(failures=[]), Trial(failures=["x"])


def simulate(rng: np.random.Generator, rates: np.ndarray, trials: int) -> RunResult:
    passes = rng.binomial(trials, rates)
    cases = [
        CaseResult(id=str(i), critical=False, trials=[PASSED] * int(n) + [FAILED] * int(trials - n))
        for i, n in enumerate(passes)
    ]
    return RunResult(suite_hash="simulated", cases=cases)


def main() -> None:
    rng = np.random.default_rng(1)
    print("| Cases | Trials | True drop | Regression | Inconclusive | Pass | Naive rule |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    for cases, trials in ((20, 5), (50, 5), (100, 5)):
        for drop in (0.0, 0.05, 0.10, 0.20):
            verdicts, naive = [], 0
            for _ in range(SIMULATIONS):
                rates = rng.beta(8, 2, size=cases)  # 80% on average
                before = simulate(rng, rates, trials)
                after = simulate(rng, rates * (1 - drop / 0.8), trials)
                result = compare(before, after)
                verdicts.append(result.verdict)
                naive += result.difference < 0
            shares = [verdicts.count(v) / SIMULATIONS for v in Verdict]
            passed, regression, inconclusive = shares
            print(
                f"| {cases} | {trials} | {drop:.0%} | {regression:.0%} | {inconclusive:.0%} "
                f"| {passed:.0%} | {naive / SIMULATIONS:.0%} |"
            )


if __name__ == "__main__":
    main()
