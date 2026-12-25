"""Runs an agent command several times per case and records every trial."""

import asyncio
import hashlib
import sys
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from evalgate.command import CommandFailed, ask
from evalgate.judge import judge
from evalgate.suite import Case, Reply, Suite


class Trial(BaseModel):
    failures: list[str]
    reply: Reply | None = None

    @property
    def passed(self) -> bool:
        return not self.failures


class CaseResult(BaseModel):
    id: str
    critical: bool
    trials: list[Trial] = Field(min_length=1)

    @property
    def pass_rate(self) -> float:
        return sum(trial.passed for trial in self.trials) / len(self.trials)

    @property
    def critical_failure(self) -> bool:
        return self.critical and self.pass_rate < 1


class RunResult(BaseModel):
    suite_hash: str
    cases: list[CaseResult]


def suite_hash(suite: Suite) -> str:
    return hashlib.sha256(suite.model_dump_json().encode()).hexdigest()[:16]


async def run_suite(
    suite: Suite, command: list[str], *, trials: int, concurrency: int, timeout_seconds: float
) -> RunResult:
    slots = asyncio.Semaphore(concurrency)

    async def run_trial(case: Case) -> Trial:
        async with slots:
            return await _run_trial(suite, case, command, timeout_seconds)

    async def run_case(case: Case) -> CaseResult:
        results = await asyncio.gather(*(run_trial(case) for _ in range(trials)))
        rate = sum(trial.passed for trial in results)
        print(f"{case.id}: {rate}/{trials}", file=sys.stderr)
        return CaseResult(id=case.id, critical=case.critical, trials=results)

    cases = await asyncio.gather(*(run_case(case) for case in suite.cases))
    return RunResult(suite_hash=suite_hash(suite), cases=cases)


async def _run_trial(suite: Suite, case: Case, command: list[str], timeout_seconds: float) -> Trial:
    """A crash, a timeout or invalid output is a failed trial: users would see a failure too."""
    try:
        reply = Reply.model_validate_json(
            await ask(command, {"input": case.input}, timeout_seconds)
        )
    except CommandFailed as error:
        return Trial(failures=[f"the agent failed: {error}"])
    except ValidationError as error:
        return Trial(failures=[f"invalid reply: {error.errors()[0]['msg']}"])
    failures = [failure for check in case.checks if (failure := check.failure(reply))]
    if not failures:  # the trial has failed already, so there is nothing to ask a judge
        for question in case.judged:
            opinion = await judge(
                suite.judge,
                question=question,
                input=case.input,
                output=reply.output,
                timeout_seconds=timeout_seconds,
            )
            if not opinion.passed:
                failures.append(f"judge: {opinion.reason}")
    return Trial(failures=failures, reply=reply)


def save(result: RunResult, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(result.model_dump_json(indent=2), encoding="utf-8")


def load(path: Path) -> RunResult:
    return RunResult.model_validate_json(path.read_text(encoding="utf-8"))
