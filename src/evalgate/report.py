from evalgate.compare import Comparison
from evalgate.judge import Calibration
from evalgate.runner import RunResult


def markdown(comparison: Comparison, candidate: RunResult) -> str:
    """A report for a terminal, a pull request comment or a CI job summary."""
    lines = [
        f"## evalgate: {comparison.verdict}",
        "",
        comparison.reason[0].upper() + comparison.reason[1:] + ".",
        "",
        f"Pass rate change: **{comparison.difference:+.1%}** "
        f"(95% interval {comparison.low:+.1%} to {comparison.high:+.1%}, "
        f"p = {comparison.p_value:.3f}, {len(comparison.changes)} cases)",
    ]
    broken = {case.id for case in candidate.cases if case.critical_failure}
    rows = [c for c in comparison.changes if c.baseline != c.candidate or c.id in broken]
    if rows:
        failures = {
            case.id: next((t.failures[0] for t in case.trials if t.failures), "")
            for case in candidate.cases
        }
        lines += [
            "",
            "| Case | Baseline | Candidate | Example failure |",
            "| --- | --- | --- | --- |",
        ]
        for change in sorted(rows, key=lambda c: c.candidate - c.baseline):
            name, failure = _cell(change.id), _cell(failures[change.id])
            lines.append(f"| {name} | {change.baseline:.0%} | {change.candidate:.0%} | {failure} |")
    return "\n".join(lines)


def calibration_markdown(result: Calibration, minimum: float) -> str:
    lines = [
        f"## judge: {result.trust(minimum)}",
        "",
        f"| Answers | Judged correctly | 95% interval | Verdict at {minimum * 100:g}% |",
        "| --- | --- | --- | --- |",
    ]
    for name, share in (("good", result.good), ("bad", result.bad)):
        low, high = share.interval
        lines.append(
            f"| {name} | {share.right} of {share.total} | {low:.1%} to {high:.1%} "
            f"| {share.trust(minimum)} |"
        )
    drop = 10 * result.visible_drop
    lines += ["", f"With these mistakes a real 10-point drop would look like {drop:.1f} points."]
    if result.mistakes:
        lines += ["", "| Label | Question | Answer | Judge |", "| --- | --- | --- | --- |"]
        for label, reason in result.mistakes:
            cells = ("good" if label.passed else "bad", label.question, label.output, reason)
            lines.append(f"| {' | '.join(map(_cell, cells))} |")
    return "\n".join(lines)


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")
