"""Catches LLM agent regressions without failing on random noise."""

import argparse
import asyncio
import math
import sys
from collections.abc import Callable
from pathlib import Path

import yaml

from evalgate.compare import Verdict, compare
from evalgate.judge import Trust, calibrate, load_labels
from evalgate.report import calibration_markdown, markdown
from evalgate.runner import load, run_suite, save
from evalgate.suite import load_suite

EXIT_CODES = {
    Verdict.PASS: 0,
    Verdict.REGRESSION: 1,
    Verdict.INCONCLUSIVE: 3,
    Trust.RELIABLE: 0,
    Trust.UNRELIABLE: 1,
    Trust.INCONCLUSIVE: 3,
}


def positive(kind: type) -> Callable[[str], float]:
    def parse(text: str) -> float:
        value = kind(text)
        if not 0 < value < math.inf:
            raise ValueError
        return value

    parse.__name__ = f"positive {kind.__name__}"
    return parse


def share(text: str) -> float:
    value = float(text)
    if not 0 <= value <= 1:
        raise ValueError
    return value


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # Windows redirects in a local encoding
    try:
        sys.exit(_main())
    except (OSError, ValueError, yaml.YAMLError) as error:
        # Python would exit with 1, which means a regression here.
        print(f"evalgate: {error}", file=sys.stderr)
        sys.exit(2)


def _main() -> int:
    parser = argparse.ArgumentParser(prog="evalgate", description=__doc__)
    commands = parser.add_subparsers(dest="name", required=True)

    run = commands.add_parser("run", help="run an agent on a suite")
    run.add_argument("suite", type=Path)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--trials", type=positive(int), default=5)
    run.add_argument("--concurrency", type=positive(int), default=8)
    run.add_argument("--timeout", type=positive(float), default=60, help="seconds per trial")
    run.add_argument("command", nargs="+", metavar="-- command", help="the agent to run")

    comparison = commands.add_parser("compare", help="compare a candidate with a baseline")
    comparison.add_argument("baseline", type=Path)
    comparison.add_argument("candidate", type=Path)
    comparison.add_argument("--max-drop", type=share, default=0.05)

    judge = commands.add_parser("judge", help="test a judge on answers that a person has labelled")
    judge.add_argument("labels", type=Path)
    judge.add_argument("--min-accuracy", type=share, default=0.8)
    judge.add_argument("--concurrency", type=positive(int), default=8)
    judge.add_argument("--timeout", type=positive(float), default=60, help="seconds per answer")
    judge.add_argument("command", nargs="+", metavar="-- command", help="the judge to test")
    args = parser.parse_args()

    if args.name == "run":
        result = asyncio.run(
            run_suite(
                load_suite(args.suite),
                args.command,
                trials=args.trials,
                concurrency=args.concurrency,
                timeout_seconds=args.timeout,
            )
        )
        save(result, args.out)
        return 0
    if args.name == "judge":
        calibration = asyncio.run(
            calibrate(
                load_labels(args.labels),
                args.command,
                concurrency=args.concurrency,
                timeout_seconds=args.timeout,
            )
        )
        trust = calibration.trust(args.min_accuracy)
        print(calibration_markdown(calibration, args.min_accuracy))
        return EXIT_CODES[trust]
    candidate = load(args.candidate)
    result = compare(load(args.baseline), candidate, max_drop=args.max_drop)
    print(markdown(result, candidate))
    return EXIT_CODES[result.verdict]
