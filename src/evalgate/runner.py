"""Runs an agent command several times per case and records every trial."""

import asyncio
import contextlib
import hashlib
import json
import sys
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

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
            return await _run_trial(case, command, timeout_seconds)

    async def run_case(case: Case) -> CaseResult:
        results = await asyncio.gather(*(run_trial(case) for _ in range(trials)))
        rate = sum(trial.passed for trial in results)
        print(f"{case.id}: {rate}/{trials}", file=sys.stderr)
        return CaseResult(id=case.id, critical=case.critical, trials=results)

    cases = await asyncio.gather(*(run_case(case) for case in suite.cases))
    return RunResult(suite_hash=suite_hash(suite), cases=cases)


async def _run_trial(case: Case, command: list[str], timeout_seconds: float) -> Trial:
    """A crash, a timeout or invalid output is a failed trial: users would see a failure too."""
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    request = json.dumps({"input": case.input}).encode()
    try:
        async with asyncio.timeout(timeout_seconds):
            stdout, stderr = await process.communicate(request)
    except TimeoutError:
        return Trial(failures=[f"no reply in {timeout_seconds:g} s"])
    finally:  # also when the whole run is cancelled
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
    if process.returncode != 0:
        reason = stderr.decode(errors="replace").strip()[-500:]
        return Trial(failures=[f"the agent exited with {process.returncode}: {reason}"])
    try:
        reply = Reply.model_validate_json(stdout)
    except ValidationError as error:
        return Trial(failures=[f"invalid reply: {error.errors()[0]['msg']}"])
    failures = [failure for check in case.checks if (failure := check.failure(reply))]
    return Trial(failures=failures, reply=reply)


def save(result: RunResult, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(result.model_dump_json(indent=2), encoding="utf-8")


def load(path: Path) -> RunResult:
    return RunResult.model_validate_json(path.read_text(encoding="utf-8"))
