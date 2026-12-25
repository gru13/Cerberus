"""Intent: Run the readiness checks, each with a hard time limit."""

import asyncio
from collections.abc import Coroutine

from sqlalchemy.ext.asyncio import AsyncEngine

from cerberus.config import Settings
from cerberus.platform.health.checks import (
    check_data_dir,
    check_database,
    check_disk,
    check_docker,
)
from cerberus.platform.health.errors import NotReadyError
from cerberus.platform.health.schemas import Checks, CheckStatus, Ready

CHECK_LIMIT_S = 2.0

# Why: the event loop holds only weak references; a cancelled check must live until it ends.
_late_checks: set[asyncio.Task[bool]] = set()


def _forget(task: asyncio.Task[bool]) -> None:
    """Drop a late check after it ends.

    Functional: The result of a late check has no effect.
    Technical: Reads the exception, so asyncio does not print it at garbage collection.
    """
    _late_checks.discard(task)
    if not task.cancelled():
        task.exception()


async def _run_limited(check: Coroutine[None, None, bool]) -> CheckStatus:
    """Run one check and give "fail" when it does not end in time.

    Functional: A hung dependency never holds the request for longer than the limit.
    Technical: Cancels a late check but does not wait for it, because the cleanup of a
        database connection can take seconds more. A thread cannot stop; it ends alone.
    Limits: 2 s.
    """
    task = asyncio.create_task(check)
    try:
        done, _ = await asyncio.wait({task}, timeout=CHECK_LIMIT_S)
    finally:
        if not task.done():
            task.cancel()
            _late_checks.add(task)
            task.add_done_callback(_forget)
    return "pass" if done and task.result() else "fail"


async def check_readiness(settings: Settings, engine: AsyncEngine) -> Ready:
    """Run the four checks at the same time and return the result when all pass.

    Functional: One failed check makes the API not ready; the error names each result.
    Technical: `asyncio.gather` over the limited checks, so the total time is one limit.
    Errors: NotReadyError (one or more checks fail).
    """
    database, docker, disk, data_dir = await asyncio.gather(
        _run_limited(check_database(engine)),
        _run_limited(check_docker(settings.docker_host)),
        _run_limited(check_disk(settings.data_dir)),
        _run_limited(check_data_dir(settings.data_dir)),
    )
    checks = Checks(database=database, docker=docker, disk=disk, data_dir=data_dir)
    if "fail" in (database, docker, disk, data_dir):
        raise NotReadyError(details=checks.model_dump())
    return Ready(status="ready", checks=checks)
