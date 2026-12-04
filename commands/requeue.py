"""
Requeue commands stranded in ``running`` when the worker starts.

surreal-commands marks a command ``running`` when it picks it up and only
drains ``new`` commands on startup. If the worker process is killed mid-job
(container recreate, ``podman stop`` timeout, OOM), the job stays ``running``
forever and nothing ever retries it.

Open Notebook runs a single worker process, so at worker startup every
``running`` command is by definition stranded and can be safely reset to
``new``. Deployments that run several worker processes against one database
must set ``OPEN_NOTEBOOK_WORKER_REQUEUE_STRANDED=false`` (another worker may
legitimately be executing those jobs).

Two guards keep a requeue from doing harm:

- Commands that are not safe to run twice (``NOT_RERUNNABLE``: a podcast
  creates a new episode and pays for every LLM/TTS call again; an insight is
  a bare CREATE) are marked ``failed`` instead of re-run.
- Each command is requeued at most ``MAX_REQUEUES`` times, counted in its
  ``requeued`` field, so a job that kills the worker cannot crash-loop it.
"""

import asyncio
import os
import sys
import threading
from pathlib import Path

from loguru import logger

from open_notebook.database.repository import repo_query

WORKER_ENTRYPOINT = "surreal-commands-worker"

MAX_REQUEUES = 2
NOT_RERUNNABLE = ("generate_podcast", "create_insight")
# Server-side bound, shorter than the thread join below, so a slow UPDATE can
# never land after the worker has started and flip its live jobs back to 'new'.
QUERY_TIMEOUT = "20s"
JOIN_TIMEOUT_SECONDS = 30
INTERRUPTED_MESSAGE = (
    "Interrupted by a worker restart and not re-run automatically "
    "({reason}). Start it again if you still need it."
)


def _is_worker_process() -> bool:
    """True only inside the surreal-commands worker (never in the API)."""
    argv0 = Path(sys.argv[0]).name if sys.argv else ""
    return argv0 == WORKER_ENTRYPOINT


def _enabled() -> bool:
    return os.environ.get(
        "OPEN_NOTEBOOK_WORKER_REQUEUE_STRANDED", "true"
    ).lower() not in (
        "0",
        "false",
        "no",
    )


async def requeue_stranded_commands() -> int:
    """Requeue safe ``running`` commands, fail the rest; returns how many were requeued."""
    failed = await repo_query(
        "UPDATE command SET status = 'failed', error_message = "
        "IF name IN $unsafe THEN $unsafe_msg ELSE $limit_msg END "
        "WHERE status = 'running' AND (name IN $unsafe OR (requeued ?? 0) >= $max) "
        f"RETURN id, name TIMEOUT {QUERY_TIMEOUT}",
        {
            "unsafe": list(NOT_RERUNNABLE),
            "max": MAX_REQUEUES,
            "unsafe_msg": INTERRUPTED_MESSAGE.format(
                reason="running it twice is not safe"
            ),
            "limit_msg": INTERRUPTED_MESSAGE.format(
                reason=f"already requeued {MAX_REQUEUES} times"
            ),
        },
    )
    if isinstance(failed, list) and failed:
        names = ", ".join(sorted({str(r.get("name")) for r in failed}))
        logger.warning(
            f"Marked {len(failed)} interrupted command(s) failed instead of "
            f"re-running them ({names})."
        )
    rows = await repo_query(
        "UPDATE command SET status = 'new', result = NONE, error_message = NONE, "
        "requeued = (requeued ?? 0) + 1 "
        f"WHERE status = 'running' RETURN id TIMEOUT {QUERY_TIMEOUT}"
    )
    count = len(rows) if isinstance(rows, list) else 0
    if count:
        logger.warning(
            f"Requeued {count} command(s) left in 'running' by a previous worker "
            "process (they were interrupted and will be re-executed)."
        )
    else:
        logger.debug("No stranded 'running' commands to requeue")
    return count


def _run_in_fresh_loop() -> int:
    result: dict[str, int] = {"count": 0}

    def target() -> None:
        try:
            result["count"] = asyncio.run(requeue_stranded_commands())
        except Exception as e:  # never block worker startup on this
            logger.warning(f"Could not requeue stranded commands: {e}")

    # A dedicated thread + loop works whether or not the importing process
    # already has an event loop running.
    t = threading.Thread(target=target, name="requeue-stranded", daemon=False)
    t.start()
    t.join(timeout=JOIN_TIMEOUT_SECONDS)
    return result["count"]


def requeue_on_worker_start() -> int:
    """Import-time hook: requeue stranded commands if this is the worker."""
    if not _is_worker_process() or not _enabled():
        return 0
    return _run_in_fresh_loop()
