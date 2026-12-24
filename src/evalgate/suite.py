"""Test cases and the checks an agent's reply must pass."""

import re
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ToolCall(BaseModel):
    name: str
    arguments: dict[str, Any] = {}


class Reply(BaseModel):
    """What the agent prints. Extra fields are ignored, here and in the tool calls."""

    output: str
    tool_calls: list[ToolCall] = []


class Contains(Strict):
    type: Literal["contains"]
    text: str

    def failure(self, reply: Reply) -> str | None:
        if self.text.lower() not in reply.output.lower():
            return f"the output does not contain {self.text!r}"
        return None


class Matches(Strict):
    type: Literal["matches"]
    pattern: str

    @field_validator("pattern")
    @classmethod
    def compiles(cls, value: str) -> str:
        try:
            re.compile(value)
        except re.error as error:
            raise ValueError(f"invalid pattern: {error}") from None
        return value

    def failure(self, reply: Reply) -> str | None:
        if not re.search(self.pattern, reply.output):
            return f"the output does not match {self.pattern!r}"
        return None


class Excludes(Strict):
    type: Literal["excludes"]
    text: str

    def failure(self, reply: Reply) -> str | None:
        if self.text.lower() in reply.output.lower():
            return f"the output contains {self.text!r}"
        return None


class Calls(Strict):
    """The tool was called. `arguments` may list only the arguments that matter."""

    type: Literal["calls"]
    tool: str
    arguments: dict[str, Any] = {}

    def failure(self, reply: Reply) -> str | None:
        for call in reply.tool_calls:
            if call.name == self.tool and self.arguments.items() <= call.arguments.items():
                return None
        return f"{self.tool} was not called with {self.arguments}"


class NeverCalls(Strict):
    type: Literal["never_calls"]
    tool: str

    def failure(self, reply: Reply) -> str | None:
        if any(call.name == self.tool for call in reply.tool_calls):
            return f"{self.tool} was called"
        return None


Check = Annotated[Contains | Matches | Excludes | Calls | NeverCalls, Field(discriminator="type")]


class Case(Strict):
    id: str
    input: str
    checks: list[Check] = []
    # Questions about the answer for the judge. "Yes" must mean that the answer is good.
    judged: list[str] = []
    # A critical case must pass every trial, whatever the statistics say.
    critical: bool = False

    @model_validator(mode="after")
    def has_a_check(self) -> "Case":
        if not self.checks and not self.judged:
            raise ValueError("a case needs checks or questions for the judge")
        return self


class Suite(Strict):
    cases: list[Case] = Field(min_length=1)
    judge: list[str] = []  # a command

    @model_validator(mode="after")
    def ids_are_unique(self) -> "Suite":
        ids = [case.id for case in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("case ids must be unique")
        if not self.judge and any(case.judged for case in self.cases):
            raise ValueError("the suite has questions for a judge but no judge command")
        return self


def load_suite(path: Path) -> Suite:
    return Suite.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
