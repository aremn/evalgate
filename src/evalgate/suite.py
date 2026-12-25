"""Test cases and the checks an agent's reply must pass."""

import math
import re
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    field_validator,
    model_validator,
)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _finite(value: JsonValue) -> JsonValue:
    # Non-finite numbers would silently become null in the saved run and suite hash.
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("tool arguments must contain only finite numbers")
    if isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            _finite(item)
    return value


Arguments = dict[str, Annotated[JsonValue, AfterValidator(_finite)]]


class ToolCall(BaseModel):
    name: str
    arguments: Arguments = {}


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
    arguments: Arguments = {}

    def failure(self, reply: Reply) -> str | None:
        for call in reply.tool_calls:
            if call.name == self.tool and all(
                name in call.arguments and _same(value, call.arguments[name])
                for name, value in self.arguments.items()
            ):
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


def _same(a: Any, b: Any) -> bool:
    """Equal as JSON. In Python, true equals 1."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[key], b[key]) for key in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(_same, a, b))
    return isinstance(a, bool) == isinstance(b, bool) and a == b


class _Loader(yaml.SafeLoader):
    """Without this, the second `checks` of a case would silently replace the first."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        keys = [key.value for key, _ in node.value]
        if repeated := {key for key in keys if keys.count(key) > 1}:
            problem = f"repeated keys: {', '.join(sorted(repeated))}"
            raise yaml.MarkedYAMLError(problem=problem, problem_mark=node.start_mark)
        return super().construct_mapping(node, deep)


def load_yaml(path: Path) -> object:
    return yaml.load(path.read_text(encoding="utf-8"), _Loader)


def load_suite(path: Path) -> Suite:
    return Suite.model_validate(load_yaml(path))
