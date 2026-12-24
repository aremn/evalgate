"""Catches LLM agent regressions without failing on random noise."""

import argparse
import asyncio
import sys
from pathlib import Path

from evalgate.compare import Verdict, compare
from evalgate.report import markdown
from evalgate.runner import load, run_suite, save
from evalgate.suite import load_suite

EXIT_CODES = {Verdict.PASS: 0, Verdict.REGRESSION: 1, Verdict.INCONCLUSIVE: 3}


def main() -> None:
    parser = argparse.ArgumentParser(prog="evalgate", description=__doc__)
    commands = parser.add_subparsers(dest="name", required=True)

    run = commands.add_parser("run", help="run an agent on a suite")
    run.add_argument("suite", type=Path)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--trials", type=int, default=5)
    run.add_argument("--concurrency", type=int, default=8)
    run.add_argument("--timeout", type=float, default=60, help="seconds per trial")
    run.add_argument("command", nargs="+", metavar="-- command", help="the agent to run")

    comparison = commands.add_parser("compare", help="compare a candidate with a baseline")
    comparison.add_argument("baseline", type=Path)
    comparison.add_argument("candidate", type=Path)
    comparison.add_argument("--max-drop", type=float, default=0.05)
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
        return
    candidate = load(args.candidate)
    result = compare(load(args.baseline), candidate, max_drop=args.max_drop)
    print(markdown(result, candidate))
    sys.exit(EXIT_CODES[result.verdict])
