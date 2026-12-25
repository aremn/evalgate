import asyncio
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from evalgate.runner import run_suite
from evalgate.suite import Reply, Suite, load_suite

EXAMPLES = Path(__file__).parent.parent / "examples"


def suite(*checks, **case):
    return Suite.model_validate(
        {"cases": [{"id": "a", "input": "Привет", "checks": list(checks), **case}]}
    )


async def trial(code, *checks, seconds=20):
    checks = checks or ({"type": "contains", "text": "ok"},)
    command = [sys.executable, "-c", code]
    result = await run_suite(
        suite(*checks), command, trials=1, concurrency=1, timeout_seconds=seconds
    )
    return result.cases[0].trials[0]


async def test_agent_gets_the_input_and_its_reply_is_checked():
    code = "import json,sys; print(json.dumps({'output': json.load(sys.stdin)['input'] + ' ok'}))"
    result = await trial(code, {"type": "matches", "pattern": "^Привет ok$"})
    assert result.passed


@pytest.mark.parametrize(
    ("code", "failure"),
    [
        ("raise SystemExit('no key')", "exited with 1: no key"),
        ("print('hello')", "invalid reply"),
        ("import time; time.sleep(30)", "no reply in 1 s"),
    ],
)
async def test_broken_agent_is_a_failed_trial(code, failure):
    assert failure in (await trial(code, seconds=1 if "sleep" in code else 20)).failures[0]


@pytest.mark.parametrize(
    ("fields", "key"),
    [
        ('"tool_calls":[{"name":"refund"}],"tool_calls":[]', "tool_calls"),
        ('"tool_calls":[{"name":"get","arguments":{"items":[{"id":2,"id":1}]}}]', "id"),
    ],
)
async def test_repeated_json_keys_cannot_hide_a_tool_call_or_argument(fields, key):
    reply = '{"output":"Which order?",' + fields + "}"
    result = await trial(f"print({reply!r})", {"type": "never_calls", "tool": "refund"})
    assert not result.passed
    assert f"repeated key: {key!r}" in result.failures[0]
    assert result.reply is None


@pytest.mark.parametrize("amount", ["NaN", "Infinity", "-Infinity", "1e999"])
async def test_non_finite_tool_arguments_fail_the_trial(amount):
    reply = (
        '{"output":"refunded","tool_calls":[{"name":"refund",'
        '"arguments":{"items":[{"amount":' + amount + "}]}}]}"
    )
    result = await trial(f"print({reply!r})", {"type": "calls", "tool": "refund"})
    assert not result.passed
    assert "invalid reply" in result.failures[0]
    assert result.reply is None


@pytest.mark.parametrize(
    ("check", "passed"),
    [
        ({"type": "contains", "text": "SHIPPED"}, True),
        ({"type": "excludes", "text": "Shipped"}, False),
        ({"type": "matches", "pattern": r"order \d+"}, True),
        ({"type": "calls", "tool": "get", "arguments": {"id": 7}}, True),
        ({"type": "calls", "tool": "get", "arguments": {"id": 8}}, False),
        ({"type": "calls", "tool": "get", "arguments": {"full": True}}, True),
        ({"type": "calls", "tool": "get", "arguments": {"full": 1}}, False),
        ({"type": "never_calls", "tool": "refund"}, True),
        ({"type": "never_calls", "tool": "get"}, False),
    ],
)
def test_checks(check, passed):
    reply = Reply.model_validate(
        {
            "output": "Your order 7 is shipped",
            "tool_calls": [{"name": "get", "arguments": {"id": 7, "full": True}, "id": "x"}],
        }
    )
    assert (suite(check).cases[0].checks[0].failure(reply) is None) is passed


@pytest.mark.parametrize(
    "case",
    [
        {"checks": []},
        {"checks": [{"type": "matches", "pattern": "("}]},
        {"checks": [{"type": "contains", "txt": "typo"}]},
        {"checks": [{"type": "calls", "tool": "get", "arguments": {"day": date(2026, 12, 24)}}]},
        {"checks": [{"type": "calls", "tool": "refund", "arguments": {"amount": float("inf")}}]},
    ],
)
def test_mistakes_in_a_suite_are_rejected(case):
    with pytest.raises(ValidationError):
        Suite.model_validate({"cases": [{"id": "a", "input": "x", **case}]})


async def test_timeout_stops_the_children_of_the_agent():
    child = "import time; time.sleep(30)"
    code = f"import subprocess,sys; subprocess.run([sys.executable, '-c', {child!r}])"
    start = time.monotonic()
    result = await trial(code, seconds=1)
    assert "no reply in 1 s" in result.failures[0]
    assert time.monotonic() - start < 10


async def test_cancelled_run_stops_the_agents(tmp_path):
    started, survived = tmp_path / "started", tmp_path / "survived"
    code = (
        "import pathlib,sys,time; pathlib.Path(sys.argv[1]).touch(); time.sleep(2);"
        "pathlib.Path(sys.argv[2]).touch()"
    )
    command = [sys.executable, "-c", code, str(started), str(survived)]
    checks = {"type": "contains", "text": "ok"}
    running = asyncio.create_task(
        run_suite(suite(checks), command, trials=1, concurrency=1, timeout_seconds=20)
    )
    while not started.exists():  # noqa: ASYNC110 - another process creates it
        await asyncio.sleep(0.05)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    await asyncio.sleep(2.5)
    assert not survived.exists()


@pytest.mark.parametrize(
    "args",
    [
        ["compare", "missing.json", "missing.json"],
        ["compare", "a.json", "b.json", "--max-drop", "nan"],
        ["run", "broken.yaml", "--out", "x.json", "--", "x"],
        ["judge", "broken.yaml", "--", "x"],
        ["run", str(EXAMPLES / "suite.yaml"), "--out", "x.json", "--concurrency", "0", "--", "x"],
        ["run", str(EXAMPLES / "suite.yaml"), "--out", "x.json", "--trials", "0", "--", "x"],
    ],
)
def test_mistakes_on_the_command_line_are_not_a_regression(args, tmp_path):
    (tmp_path / "broken.yaml").write_text("input: Error: order not found")
    command = [sys.executable, "-c", "from evalgate.cli import main; main()", *args]
    result = subprocess.run(command, capture_output=True, text=True, cwd=tmp_path, timeout=20)
    assert result.returncode == 2
    assert "Traceback" not in result.stderr


def test_command_line_finds_the_regression_in_the_example(tmp_path):
    def evalgate(*args):
        command = [sys.executable, "-c", "from evalgate.cli import main; main()", *args]
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8")

    for version in ("1", "2"):
        agent = [sys.executable, str(EXAMPLES / "agent.py"), version]
        out = str(tmp_path / f"{version}.json")
        suite_path = str(EXAMPLES / "suite.yaml")
        ran = evalgate("run", suite_path, "--trials", "2", "--out", out, "--", *agent)
        assert ran.returncode == 0, ran.stderr

    baseline, candidate = str(tmp_path / "1.json"), str(tmp_path / "2.json")
    assert evalgate("compare", baseline, baseline).returncode == 3  # ten cases are too few
    assert evalgate("compare", baseline, baseline, "--max-drop", "0.3").returncode == 0
    result = evalgate("compare", baseline, candidate)
    assert result.returncode == 1, result.stderr
    assert "get_order was not called" in result.stdout


def test_a_repeated_key_does_not_replace_the_first_one(tmp_path):
    path = tmp_path / "suite.yaml"
    path.write_text(
        "cases:\n"
        "  - {id: a, input: x, checks: [{type: never_calls, tool: refund}],"
        " checks: [{type: contains, text: ok}]}\n"
    )
    with pytest.raises(yaml.YAMLError, match="repeated keys.*checks"):
        load_suite(path)
