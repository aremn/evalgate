import sys

import pytest
import yaml
from pydantic import ValidationError

from evalgate.judge import (
    Calibration,
    JudgeError,
    Label,
    Labels,
    Share,
    Trust,
    calibrate,
    load_labels,
)
from evalgate.report import calibration_markdown
from evalgate.runner import run_suite
from evalgate.suite import Suite

AGENT = [sys.executable, "-c", 'print(\'{"output": "fine"}\')']


def judge(rule: str) -> list[str]:
    code = (
        "import json, sys; r = json.load(sys.stdin); "
        f"print(json.dumps({{'passed': {rule}, 'reason': 'because'}}))"
    )
    return [sys.executable, "-c", code]


async def trial(judge, checks=()):
    case = {"id": "a", "input": "Hi", "checks": list(checks), "judged": ["Is it polite?"]}
    suite = Suite.model_validate({"cases": [case], "judge": judge})
    result = await run_suite(suite, AGENT, trials=1, concurrency=1, timeout_seconds=20)
    return result.cases[0].trials[0]


async def test_the_judge_sees_the_question_and_the_answer():
    rule = "[r['question'], r['input'], r['output']] == ['Is it polite?', 'Hi', 'fine']"
    assert (await trial(judge(rule))).passed


async def test_a_no_from_the_judge_fails_the_trial():
    assert (await trial(judge("False"))).failures == ["judge: because"]


async def test_a_broken_judge_stops_the_run_instead_of_blaming_the_agent():
    with pytest.raises(JudgeError, match="exited with 1"):
        await trial([sys.executable, "-c", "raise SystemExit(1)"])
    with pytest.raises(JudgeError, match="invalid reply"):
        await trial([sys.executable, "-c", "print('yes')"])


async def test_repeated_passed_in_judge_reply_stops_the_run():
    reply = '{"passed":false,"passed":true,"reason":"because"}'
    with pytest.raises(JudgeError, match="repeated key: 'passed'"):
        await trial([sys.executable, "-c", f"print({reply!r})"])


async def test_the_judge_is_not_asked_after_a_failed_check():
    broken = [sys.executable, "-c", "raise SystemExit(1)"]
    failures = (await trial(broken, [{"type": "contains", "text": "other"}])).failures
    assert len(failures) == 1


def test_questions_need_a_judge():
    with pytest.raises(ValidationError, match="no judge command"):
        Suite.model_validate({"cases": [{"id": "a", "input": "x", "judged": ["Good?"]}]})


def labels(good: int, bad: int) -> list[Label]:
    return [
        Label(question="Good?", input="", output="good" if passed else "bad", passed=passed)
        for passed in [True] * good + [False] * bad
    ]


@pytest.mark.parametrize(
    ("rule", "trust", "visible"),
    [
        ("r['output'] == 'good'", Trust.RELIABLE, 1.0),
        ("True", Trust.UNRELIABLE, 0.0),  # accepts everything
    ],
)
async def test_a_judge_must_know_both_good_and_bad_answers(rule, trust, visible):
    result = await calibrate(labels(20, 20), judge(rule), concurrency=8, timeout_seconds=20)
    assert result.trust(0.8) == trust
    assert result.visible_drop == visible
    assert len(result.mistakes) == 40 - result.good.right - result.bad.right


async def test_a_few_labels_prove_nothing():
    rule = "r['output'] == 'good'"
    result = await calibrate(labels(3, 3), judge(rule), concurrency=8, timeout_seconds=20)
    assert result.trust(0.8) == Trust.INCONCLUSIVE


def test_labels_need_both_kinds():
    with pytest.raises(ValidationError, match="both good and bad"):
        Labels(labels=labels(5, 0))


def test_repeated_passed_cannot_reverse_a_human_label(tmp_path):
    path = tmp_path / "labels.yaml"
    path.write_text(
        "labels:\n"
        "  - {question: 'Good?', input: x, output: good, passed: true, passed: false}\n"
        "  - {question: 'Good?', input: y, output: good, passed: true}\n"
    )
    with pytest.raises(yaml.YAMLError, match="repeated keys.*passed"):
        load_labels(path)


@pytest.mark.parametrize(
    ("right", "total", "minimum", "expected"),
    [(6, 6, 1.0, Trust.INCONCLUSIVE), (0, 5, 0.0, Trust.RELIABLE)],
)
def test_rounding_does_not_change_trust_at_extreme_thresholds(right, total, minimum, expected):
    share = Share(right=right, total=total)
    result = Calibration(good=share, bad=share, mistakes=[])
    assert result.trust(minimum) == expected


@pytest.mark.parametrize(("right", "total", "low"), [(23, 24, "79.8%"), (60, 67, "80.0%")])
def test_report_identifies_which_interval_straddles_the_threshold(right, total, low):
    result = Calibration(
        good=Share(right=24, total=24), bad=Share(right=right, total=total), mistakes=[]
    )
    report = calibration_markdown(result, 0.8)
    assert "Verdict at 80%" in report
    assert "| good | 24 of 24 | 86.2% to 100.0% | reliable |" in report
    bad = next(line for line in report.splitlines() if line.startswith("| bad |"))
    assert f"| {right} of {total} | {low} to " in bad
    assert bad.endswith("| inconclusive |")
    assert "## judge: reliable" in calibration_markdown(result, 0.79)


def test_wilson_interval_matches_known_values():
    assert Share(right=20, total=20).interval == pytest.approx((0.839, 1.0), abs=0.001)
    assert Share(right=8, total=10).interval == pytest.approx((0.490, 0.943), abs=0.001)
