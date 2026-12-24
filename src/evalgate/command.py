"""Agents and judges are commands: JSON on stdin, JSON on stdout."""

import asyncio
import contextlib
import json
from typing import Any


class CommandFailed(Exception):
    pass


async def ask(command: list[str], request: dict[str, Any], timeout_seconds: float) -> bytes:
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
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
    if process.returncode != 0:
        reason = stderr.decode(errors="replace").strip()[-500:]
        raise CommandFailed(f"exited with {process.returncode}: {reason}")
    return stdout
