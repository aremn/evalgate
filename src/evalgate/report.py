from evalgate.compare import Comparison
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
    changed = [c for c in comparison.changes if c.baseline != c.candidate]
    if changed:
        failures = {
            case.id: next((t.failures[0] for t in case.trials if t.failures), "")
            for case in candidate.cases
        }
        lines += [
            "",
            "| Case | Baseline | Candidate | Example failure |",
            "| --- | --- | --- | --- |",
        ]
        for change in sorted(changed, key=lambda c: c.candidate - c.baseline):
            name, failure = _cell(change.id), _cell(failures[change.id])
            lines.append(f"| {name} | {change.baseline:.0%} | {change.candidate:.0%} | {failure} |")
    return "\n".join(lines)


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")
