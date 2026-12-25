"""Agents and judges are commands: JSON on stdin, JSON on stdout."""

import asyncio
import contextlib
import json
from typing import Any

import psutil


class CommandFailed(Exception):
    pass


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    # A second tool_calls or passed would silently overwrite the first.
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"repeated key: {key!r}")
        result[key] = value
    return result


async def ask(command: list[str], request: dict[str, Any], timeout_seconds: float) -> object:
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(timeout_seconds):
            stdout, stderr = await process.communicate(json.dumps(request).encode())
    except TimeoutError:
        raise CommandFailed(f"no reply in {timeout_seconds:g} s") from None
    finally:  # also when the whole run is cancelled
        if process.returncode is None:
            _kill_tree(process.pid)
            await process.wait()
    if process.returncode != 0:
        reason = stderr.decode(errors="replace").strip()[-500:]
        raise CommandFailed(f"exited with {process.returncode}: {reason}")
    try:
        return json.loads(stdout.decode(), object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError) as error:
        raise CommandFailed(f"invalid reply: {error}") from None


def _kill_tree(pid: int) -> None:
    """A shell's child would live on, and wait() would not return while it holds the output open."""
    with contextlib.suppress(psutil.NoSuchProcess):
        process = psutil.Process(pid)
        for each in [process, *process.children(recursive=True)]:
            with contextlib.suppress(psutil.NoSuchProcess):
                each.kill()
