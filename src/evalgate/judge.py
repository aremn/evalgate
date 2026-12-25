"""A model as a judge, and the test it has to pass first.

A judge is right on some share of good answers and on some share of bad ones. Both matter: a judge
that accepts everything looks perfect on a suite where most answers are good.
"""

import asyncio
import math
from enum import StrEnum
from pathlib import Path

from pydantic import Field, ValidationError, model_validator

from evalgate.command import CommandFailed, ask
from evalgate.suite import Strict, load_yaml


class JudgeError(ValueError):
    """The judge broke. That says nothing about the agent, so the run stops."""


class Opinion(Strict):
    passed: bool
    reason: str


class Label(Strict):
    """An answer that a person has already judged."""

    question: str
    input: str
    output: str
    passed: bool


class Labels(Strict):
    labels: list[Label]

    @model_validator(mode="after")
    def both_kinds(self) -> "Labels":
        if len({label.passed for label in self.labels}) < 2:
            raise ValueError("labels need both good and bad answers")
        return self


class Trust(StrEnum):
    RELIABLE = "reliable"
    UNRELIABLE = "unreliable"
    INCONCLUSIVE = "inconclusive"


class Share(Strict):
    right: int
    total: int = Field(gt=0)

    @property
    def rate(self) -> float:
        return self.right / self.total

    @property
    def interval(self) -> tuple[float, float]:
        """Wilson 95% interval. It stays honest at 0% and 100%, where the usual one has no width."""
        z, n, p = 1.96, self.total, self.rate
        middle = (p + z * z / (2 * n)) / (1 + z * z / n)
        half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
        # Keep exact endpoints: even one rounding error can change trust at 0% or 100%.
        low = 0.0 if self.right == 0 else middle - half
        high = 1.0 if self.right == n else middle + half
        return low, high

    def trust(self, minimum: float) -> Trust:
        low, high = self.interval
        if high < minimum:
            return Trust.UNRELIABLE
        return Trust.RELIABLE if low >= minimum else Trust.INCONCLUSIVE


class Calibration(Strict):
    good: Share
    bad: Share
    mistakes: list[tuple[Label, str]]

    def trust(self, minimum: float) -> Trust:
        verdicts = {self.good.trust(minimum), self.bad.trust(minimum)}
        if Trust.UNRELIABLE in verdicts:
            return Trust.UNRELIABLE
        return Trust.INCONCLUSIVE if Trust.INCONCLUSIVE in verdicts else Trust.RELIABLE

    @property
    def visible_drop(self) -> float:
        """The share of a real drop in quality that is left after the judge's mistakes."""
        return self.good.rate + self.bad.rate - 1


def load_labels(path: Path) -> list[Label]:
    return Labels.model_validate(load_yaml(path)).labels


async def judge(
    command: list[str], *, question: str, input: str, output: str, timeout_seconds: float
) -> Opinion:
    request = {"question": question, "input": input, "output": output}
    try:
        return Opinion.model_validate_json(await ask(command, request, timeout_seconds))
    except CommandFailed as error:
        raise JudgeError(f"the judge failed: {error}") from None
    except ValidationError as error:
        raise JudgeError(f"the judge gave an invalid reply: {error.errors()[0]['msg']}") from None


async def calibrate(
    labels: list[Label], command: list[str], *, concurrency: int, timeout_seconds: float
) -> Calibration:
    slots = asyncio.Semaphore(concurrency)

    async def opinion(label: Label) -> Opinion:
        async with slots:
            return await judge(
                command,
                question=label.question,
                input=label.input,
                output=label.output,
                timeout_seconds=timeout_seconds,
            )

    opinions = await asyncio.gather(*(opinion(label) for label in labels))
    pairs = list(zip(labels, opinions, strict=True))

    def share(passed: bool) -> Share:
        same = [opinion.passed == passed for label, opinion in pairs if label.passed == passed]
        return Share(right=sum(same), total=len(same))

    return Calibration(
        good=share(True),
        bad=share(False),
        mistakes=[(label, o.reason) for label, o in pairs if label.passed != o.passed],
    )
