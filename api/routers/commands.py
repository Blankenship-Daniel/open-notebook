from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from loguru import logger
from pydantic import BaseModel, Field

from api.command_service import CommandService
from open_notebook.exceptions import OpenNotebookError

router = APIRouter()

# Commands that may be dispatched through the generic job endpoint. Each of
# these validates its own input against the database (record ids) and never
# touches user-controlled filesystem paths or URLs. Commands that DO take a
# path/URL (`process_source`) or that the dedicated endpoints validate first
# (`run_transformation`) are deliberately excluded - the sources/insights
# routers are their only supported entry points.
GENERIC_JOB_COMMANDS = frozenset(
    {
        "generate_podcast",
        "rebuild_embeddings",
        "embed_note",
        "embed_insight",
        "embed_source",
        "create_insight",
    }
)

# Commands with dedicated, validating endpoints. Rejected here with a pointer.
DEDICATED_ENDPOINT_COMMANDS = {
    "process_source": "POST /api/sources (or POST /api/sources/{id}/retry)",
    "run_transformation": "POST /api/sources/{id}/insights",
}

GENERIC_JOB_APP = "open_notebook"


class CommandExecutionRequest(BaseModel):
    command: str = Field(
        ..., description="Command function name (e.g., 'generate_podcast')"
    )
    app: str = Field(..., description="Application name (e.g., 'open_notebook')")
    input: Dict[str, Any] = Field(..., description="Arguments to pass to the command")


class CommandJobResponse(BaseModel):
    job_id: str
    status: str
    message: str


class CommandJobStatusResponse(BaseModel):
    job_id: str
    status: str
    result: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None
    created: Optional[str] = None
    updated: Optional[str] = None
    progress: Optional[Dict[str, Any]] = None


@router.post("/commands/jobs", response_model=CommandJobResponse)
async def execute_command(request: CommandExecutionRequest):
    """
    Submit a command for background processing.
    Returns immediately with job ID for status tracking.

    Example request:
    {
        "command": "generate_podcast",
        "app": "open_notebook",
        "input": {
            "episode_profile": "tech_experts",
            "speaker_profile": "tech_experts",
            "episode_name": "My Episode",
            "content": "Content to discuss"
        }
    }
    """
    if request.app != GENERIC_JOB_APP:
        raise HTTPException(status_code=400, detail=f"Unknown app '{request.app}'")
    if request.command in DEDICATED_ENDPOINT_COMMANDS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Command '{request.command}' cannot be submitted through the "
                f"generic job endpoint; use {DEDICATED_ENDPOINT_COMMANDS[request.command]}"
            ),
        )
    if request.command not in GENERIC_JOB_COMMANDS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Command '{request.command}' is not allowed here. Allowed: "
                f"{', '.join(sorted(GENERIC_JOB_COMMANDS))}"
            ),
        )

    try:
        # Submit command using app name (not module name)
        job_id = await CommandService.submit_command_job(
            module_name=request.app,  # This should be "open_notebook"
            command_name=request.command,
            command_args=request.input,
        )

        return CommandJobResponse(
            job_id=job_id,
            status="submitted",
            message=f"Command '{request.command}' submitted successfully",
        )

    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error submitting command: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to submit command")


@router.get("/commands/jobs/{job_id}", response_model=CommandJobStatusResponse)
async def get_command_job_status(job_id: str):
    """Get the status of a specific command job"""
    try:
        status_data = await CommandService.get_command_status(job_id)
        return CommandJobStatusResponse(**status_data)

    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error fetching job status: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to fetch job status")


@router.get("/commands/jobs", response_model=List[Dict[str, Any]])
async def list_command_jobs(
    command_filter: Optional[str] = Query(None, description="Filter by command name"),
    status_filter: Optional[str] = Query(None, description="Filter by status"),
    limit: int = Query(
        50, ge=1, le=500, description="Maximum number of jobs to return"
    ),
):
    """List command jobs (newest first) with optional filtering."""
    try:
        jobs = await CommandService.list_command_jobs(
            command_filter=command_filter, status_filter=status_filter, limit=limit
        )
        return jobs

    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error listing command jobs: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to list command jobs")


@router.delete("/commands/jobs/{job_id}")
async def cancel_command_job(job_id: str):
    """Cancel a queued command job.

    Marks the job ``canceled`` so the worker won't pick it up. A job that is
    already ``running`` cannot be interrupted: it is marked ``canceled`` but the
    in-flight work finishes, and the worker records its final status when done.
    Returns ``cancelled: false`` if the job had already completed or failed.
    """
    try:
        success = await CommandService.cancel_command_job(job_id)
        return {"job_id": job_id, "cancelled": success}

    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error cancelling command job: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to cancel command job")
