"""Safe, input-validated simulated recovery tools (never executes shell commands)."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Type

from pydantic import BaseModel, Field, ValidationError

from agentops.config import get_logger
from agentops.schemas.state import ToolExecutionResult

logger = get_logger(__name__)


class ServiceActionInput(BaseModel):
    service_name: str = Field(min_length=1, max_length=120)


class RestartWorkerInput(ServiceActionInput):
    graceful: bool = True


class RecycleDbPoolInput(ServiceActionInput):
    max_idle_seconds: int = Field(default=30, ge=5, le=3600)


class ClearCacheInput(ServiceActionInput):
    scope: str = Field(default="non_critical", pattern="^(non_critical|expired_only)$")


class RotateLogsInput(ServiceActionInput):
    target_partition: str = Field(default="/var/log", min_length=1, max_length=200)


class ApplyRateLimitInput(ServiceActionInput):
    requests_per_second: int = Field(default=100, ge=10, le=10000)


def _sim_restart_service_worker(params: RestartWorkerInput) -> str:
    mode = "gracefully" if params.graceful else "immediately"
    return (
        f"[SIMULATED] Restarted worker pool for '{params.service_name}' {mode}; "
        "active request threads drained and fresh workers initialized."
    )


def _sim_recycle_db_connection_pool(params: RecycleDbPoolInput) -> str:
    return (
        f"[SIMULATED] Recycled database connection pool for '{params.service_name}' "
        f"(idle timeout={params.max_idle_seconds}s); stale connections flushed."
    )


def _sim_clear_application_cache(params: ClearCacheInput) -> str:
    return (
        f"[SIMULATED] Cleared '{params.scope}' in-memory cache entries for '{params.service_name}'; "
        "heap headroom reclaimed."
    )


def _sim_rotate_and_compress_logs(params: RotateLogsInput) -> str:
    return (
        f"[SIMULATED] Rotated and compressed archived logs for '{params.service_name}' "
        f"on '{params.target_partition}'; temporary artifacts purged."
    )


def _sim_apply_rate_limit_mitigation(params: ApplyRateLimitInput) -> str:
    return (
        f"[SIMULATED] Applied protective rate limit ({params.requests_per_second} req/s) "
        f"and shed non-critical background jobs for '{params.service_name}'."
    )


class ToolSpec:
    """Metadata and validator binding for a safe simulated recovery tool."""

    def __init__(
        self,
        name: str,
        description: str,
        input_model: Type[BaseModel],
        handler: Callable[[Any], str],
    ) -> None:
        self.name = name
        self.description = description
        self.input_model = input_model
        self.handler = handler


RECOVERY_TOOL_REGISTRY: Dict[str, ToolSpec] = {
    "restart_service_worker": ToolSpec(
        name="restart_service_worker",
        description="Gracefully restart degraded application/worker processes to clear stuck threads.",
        input_model=RestartWorkerInput,
        handler=_sim_restart_service_worker,
    ),
    "recycle_db_connection_pool": ToolSpec(
        name="recycle_db_connection_pool",
        description="Flush stale database connections and reset the connection pool.",
        input_model=RecycleDbPoolInput,
        handler=_sim_recycle_db_connection_pool,
    ),
    "clear_application_cache": ToolSpec(
        name="clear_application_cache",
        description="Purge non-critical or expired in-memory cache entries to relieve RAM pressure.",
        input_model=ClearCacheInput,
        handler=_sim_clear_application_cache,
    ),
    "rotate_and_compress_logs": ToolSpec(
        name="rotate_and_compress_logs",
        description="Rotate and compress old log files and clean expired temporary files.",
        input_model=RotateLogsInput,
        handler=_sim_rotate_and_compress_logs,
    ),
    "apply_rate_limit_mitigation": ToolSpec(
        name="apply_rate_limit_mitigation",
        description="Enable protective rate limiting to relieve CPU/thread saturation.",
        input_model=ApplyRateLimitInput,
        handler=_sim_apply_rate_limit_mitigation,
    ),
}


def list_available_tools() -> List[Dict[str, str]]:
    """Return tool names and descriptions for agent planning and UI display."""
    return [
        {"name": spec.name, "description": spec.description}
        for spec in RECOVERY_TOOL_REGISTRY.values()
    ]


def execute_simulated_recovery_tool(
    action_id: str,
    tool_name: str,
    tool_args: Dict[str, Any],
) -> ToolExecutionResult:
    """Validate inputs and execute a safe simulated recovery tool."""
    if tool_name not in RECOVERY_TOOL_REGISTRY:
        msg = f"Rejected unknown or unauthorized recovery tool '{tool_name}'."
        logger.warning(msg)
        return ToolExecutionResult(
            action_id=action_id,
            tool_name=tool_name,
            status="failed",
            is_simulated=True,
            output_message=msg,
        )

    spec = RECOVERY_TOOL_REGISTRY[tool_name]
    try:
        validated = spec.input_model.model_validate(tool_args)
    except ValidationError as exc:
        msg = f"Invalid tool arguments for '{tool_name}': {exc}"
        logger.warning(msg)
        return ToolExecutionResult(
            action_id=action_id,
            tool_name=tool_name,
            status="failed",
            is_simulated=True,
            output_message=msg,
        )

    output = spec.handler(validated)
    logger.info("Executed simulated tool '%s' (%s): %s", tool_name, action_id, output)
    return ToolExecutionResult(
        action_id=action_id,
        tool_name=tool_name,
        status="executed_simulated",
        is_simulated=True,
        output_message=output,
    )
