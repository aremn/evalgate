import pytest

from evalgate.compare import Verdict, compare
from evalgate.report import markdown
from evalgate.runner import CaseResult, RunResult, Trial

PASSED, FAILED = Trial(failures=[]), Trial(failures=["wrong|\nanswer"])


def run(*passes, trials=5, critical=False, suite="s"):
    cases = [
        CaseResult(
            id=f"c{i}",
            critical=critical,
            trials=[
                Trial(failures=[] if n < passed else ["wrong|\nanswer"]) for n in range(trials)
            ],
        )
        for i, passed in enumerate(passes)
    ]
    return RunResult(suite_hash=suite, cases=cases)


def test_runs_with_different_numbers_of_trials_are_not_compared():
    with pytest.raises(ValueError, match="numbers of trials"):
        compare(run(1, 1, trials=1), run(5, 5, trials=5))


def test_equal_runs_pass_only_if_the_suite_is_large_enough():
    large = run(*[5] * 80)
    result = compare(large, large)
    assert (result.verdict, result.difference, result.p_value) == (Verdict.PASS, 0, 1)
    small = run(*[5] * 24)
    result = compare(small, small)
    assert result.verdict is Verdict.INCONCLUSIVE
    assert result.low < -0.05


def test_consistent_drop_is_a_regression():
    result = compare(run(*[5] * 10), run(*[3] * 6, *[5] * 4))
    assert result.verdict is Verdict.REGRESSION
    assert result.difference == pytest.approx(-0.24)
    # Six changed cases, all worse: the exact probability is 1/64.
    assert result.p_value == pytest.approx(1 / 64, abs=0.004)


def test_noise_in_both_directions_is_not_a_regression():
    result = compare(run(5, 4, 5, 4, 3, 5), run(4, 5, 4, 5, 3, 4))
    assert result.verdict is Verdict.INCONCLUSIVE


def test_one_very_bad_case_is_not_enough_evidence_unless_it_is_critical():
    before, after = [5] * 10, [0] + [5] * 9
    assert compare(run(*before), run(*after)).verdict is Verdict.INCONCLUSIVE
    result = compare(run(*before, critical=True), run(*after, critical=True))
    assert result.verdict is Verdict.REGRESSION
    assert "c0" in result.reason


def test_improvement_passes():
    assert compare(run(*[3] * 20), run(*[5] * 20)).verdict is Verdict.PASS


def test_same_runs_always_get_the_same_result():
    before, after = run(5, 4, 5, 2, 3), run(4, 4, 3, 2, 5)
    assert compare(before, after) == compare(before, after)


def test_different_suites_are_not_compared():
    with pytest.raises(ValueError, match="different suites"):
        compare(run(5), run(5, suite="other"))


def test_report_escapes_table_syntax():
    after = run(5, 1)
    text = markdown(compare(run(5, 5), after), after)
    assert "| c1 | 100% | 20% | wrong\\| answer |" in text
    assert "| c0 |" not in text


def test_report_explains_critical_failure_even_when_pass_rate_is_unchanged():
    before, after = run(4, 4, 5), run(4, 4, 5)
    for result in (before, after):
        result.cases[0].critical = result.cases[2].critical = True
    after.cases[0].trials[-1].failures = ["refund was called"]
    text = markdown(compare(before, after), after)
    assert "| c0 | 80% | 80% | refund was called |" in text
    assert "| c1 |" not in text
    assert "| c2 |" not in text


def test_runs_with_different_cases_are_not_compared():
    other = run(5, 5)
    other.cases[1].id = "renamed"
    with pytest.raises(ValueError, match="different cases"):
        compare(run(5, 5), other)
