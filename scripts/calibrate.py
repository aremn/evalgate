"""Measures how often the gate is wrong, on simulated agents with a known quality.

Each case gets its own pass probability, because real suites mix easy and hard cases.
"""

import itertools
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from evalgate.compare import Verdict, compare
from evalgate.runner import CaseResult, RunResult, Trial

SIMULATIONS = 300
TRIALS = 5
PASSED, FAILED = Trial(failures=[]), Trial(failures=["x"])


def simulate(rng: np.random.Generator, rates: np.ndarray, trials: int) -> RunResult:
    passes = rng.binomial(trials, rates)
    cases = [
        CaseResult(id=str(i), critical=False, trials=[PASSED] * int(n) + [FAILED] * int(trials - n))
        for i, n in enumerate(passes)
    ]
    return RunResult(suite_hash="simulated", cases=cases)


def passes(run: RunResult) -> int:
    return sum(trial.passed for case in run.cases for trial in case.trials)


def row(scenario: tuple[float, int, float]) -> str:
    average, cases, drop = scenario
    rng = np.random.default_rng(1)
    verdicts, naive = [], 0
    for _ in range(SIMULATIONS):
        rates = rng.beta(10 * average, 10 * (1 - average), size=cases)
        before = simulate(rng, rates, TRIALS)
        after = simulate(rng, rates * (1 - drop / average), TRIALS)
        result = compare(before, after)
        verdicts.append(result.verdict)
        naive += passes(after) < passes(before)
    share = {verdict: verdicts.count(verdict) / SIMULATIONS for verdict in Verdict}
    return (
        f"| {average:.0%} | {cases} | {drop:.0%} | {share[Verdict.REGRESSION]:.0%} "
        f"| {share[Verdict.INCONCLUSIVE]:.0%} | {share[Verdict.PASS]:.0%} "
        f"| {naive / SIMULATIONS:.0%} |"
    )


def main() -> None:
    print("| Pass rate | Cases | True drop | Regression | Inconclusive | Pass | Naive rule |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    scenarios = itertools.product((0.8, 0.98), (25, 50, 100, 200), (0.0, 0.05, 0.10))
    with ProcessPoolExecutor(max_workers=4) as pool:
        print(*pool.map(row, scenarios), sep="\n")


if __name__ == "__main__":
    main()
