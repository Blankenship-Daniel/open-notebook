from typing import Any, Dict, List, Optional

from loguru import logger
from surreal_commands import command_service, get_command_status, submit_command

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError, NotFoundError

# Job states surreal-commands writes to the `command` table.
COMMAND_STATUSES = frozenset({"new", "running", "completed", "failed", "canceled"})
# States in which a job can still be canceled.
CANCELABLE_STATUSES = frozenset({"new", "running"})


def _contains_nul_byte(value: Any) -> bool:
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        return any(
            _contains_nul_byte(k) or _contains_nul_byte(v) for k, v in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(_contains_nul_byte(v) for v in value)
    return False


class CommandService:
    """Generic service layer for command operations"""

    @staticmethod
    async def submit_command_job(
        module_name: str,  # Actually app_name for surreal-commands
        command_name: str,
        command_args: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Submit a generic command job for background processing"""
        try:
            # Ensure command modules are imported before submitting
            # This is needed because submit_command validates against local registry
            try:
                import commands.podcast_commands  # noqa: F401
            except ImportError as import_err:
                logger.error(f"Failed to import command modules: {import_err}")
                raise ValueError("Command modules not available")

            # submit_command writes the row before SurrealDB rejects a NUL
            # byte, and never returns its id; the row then breaks the
            # worker's queue query (#1558).
            if _contains_nul_byte(command_args):
                raise InvalidInputError(
                    "Command input contains a NUL byte (\\x00), "
                    "which the database can't store"
                )

            # surreal-commands expects: submit_command(app_name, command_name, args)
            cmd_id = submit_command(
                module_name,  # This is actually the app name (e.g., "open_notebook")
                command_name,  # Command name (e.g., "generate_podcast")
                command_args,  # Input data
            )
            # Convert RecordID to string if needed
            if not cmd_id:
                raise ValueError("Failed to get cmd_id from submit_command")
            cmd_id_str = str(cmd_id)
            logger.info(
                f"Submitted command job: {cmd_id_str} for {module_name}.{command_name}"
            )
            return cmd_id_str

        except Exception as e:
            logger.error(f"Failed to submit command job: {e}")
            raise

    @staticmethod
    async def get_command_status(job_id: str) -> Dict[str, Any]:
        """Get status of any command job"""
        try:
            status = await get_command_status(job_id)
            return {
                "job_id": job_id,
                "status": status.status if status else "unknown",
                "result": status.result if status else None,
                "error_message": getattr(status, "error_message", None)
                if status
                else None,
                "created": str(status.created)
                if status and hasattr(status, "created") and status.created
                else None,
                "updated": str(status.updated)
                if status and hasattr(status, "updated") and status.updated
                else None,
                "progress": getattr(status, "progress", None) if status else None,
            }
        except Exception as e:
            logger.error(f"Failed to get command status: {e}")
            raise

    @staticmethod
    async def list_command_jobs(
        module_filter: Optional[str] = None,
        command_filter: Optional[str] = None,
        status_filter: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """List command jobs from the ``command`` table, newest first.

        ``module_filter`` matches the app name, ``command_filter`` the command
        name and ``status_filter`` one of :data:`COMMAND_STATUSES`. Results
        omit the (potentially large) ``result`` payload; use
        :meth:`get_command_status` for a single job's full record.
        """
        if status_filter is not None and status_filter not in COMMAND_STATUSES:
            raise InvalidInputError(
                f"Invalid status filter '{status_filter}'. "
                f"Expected one of: {', '.join(sorted(COMMAND_STATUSES))}"
            )
        if limit < 1:
            raise InvalidInputError("limit must be at least 1")

        conditions: List[str] = []
        params: Dict[str, Any] = {"limit": limit}
        if module_filter:
            conditions.append("app = $app")
            params["app"] = module_filter
        if command_filter:
            conditions.append("name = $name")
            params["name"] = command_filter
        if status_filter:
            conditions.append("status = $status")
            params["status"] = status_filter

        where = f"WHERE {' AND '.join(conditions)} " if conditions else ""
        rows = await repo_query(
            "SELECT id, app, name, status, error_message, created, updated "
            f"FROM command {where}ORDER BY created DESC LIMIT $limit",
            params,
        )

        jobs: List[Dict[str, Any]] = []
        for row in rows or []:
            jobs.append(
                {
                    "job_id": str(row.get("id")),
                    "app": row.get("app"),
                    "command": row.get("name"),
                    "status": row.get("status"),
                    "error_message": row.get("error_message") or None,
                    "created": str(row["created"]) if row.get("created") else None,
                    "updated": str(row["updated"]) if row.get("updated") else None,
                }
            )
        return jobs

    @staticmethod
    async def cancel_command_job(job_id: str) -> bool:
        """Mark a job ``canceled``.

        surreal-commands has no way to interrupt a task the worker is already
        executing, so cancellation is best-effort:

        - ``new`` jobs are skipped by the worker once their status is no
          longer ``new`` (its LIVE query only dispatches ``new`` records).
        - ``running`` jobs keep running to completion; the worker overwrites
          the status with the real outcome (``completed``/``failed``) when the
          in-flight work finishes.

        Returns ``True`` if the status was set to ``canceled``, ``False`` if
        the job had already reached a terminal state.
        """
        try:
            status = await get_command_status(job_id)
        except ValueError as e:
            # surreal-commands raises ValueError for an unknown command id
            raise NotFoundError(f"Command job '{job_id}' not found") from e

        current = (
            status.status.value
            if hasattr(status.status, "value")
            else str(status.status)
        )
        if current not in CANCELABLE_STATUSES:
            logger.info(f"Job {job_id} is already '{current}'; nothing to cancel")
            return False

        # surreal-commands' own status-update helper (same one the worker uses).
        await command_service.update_command_result(
            str(ensure_record_id(job_id)),
            "canceled",
            {},
            "Canceled by user",
        )
        if current == "running":
            logger.info(
                f"Job {job_id} marked canceled while running; in-flight work will "
                "finish and the worker will record its final status"
            )
        else:
            logger.info(f"Job {job_id} canceled")
        return True
