"""Agent 4: Resolution Agent — plans safe simulated recovery actions and handles human approval."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import interrupt

from agentops.agents.llm import get_gemini_llm
from agentops.config import get_logger
from agentops.schemas.incident import IncidentInput
from agentops.schemas.state import (
    AgentOpsState,
    InvestigationResult,
    KnowledgeResult,
    ProposedAction,
    ResolutionPlan,
    ToolExecutionResult,
    TriageResult,
    WorkflowStepLog,
)
from agentops.tools.recovery_tools import (
    RECOVERY_TOOL_REGISTRY,
    execute_simulated_recovery_tool,
    list_available_tools,
)

logger = get_logger(__name__)

_RESOLUTION_SYSTEM_PROMPT = """You are Agent 4 (Resolution Agent) in an autonomous IT Incident Management System (AgentOps).
Create a safe, simulated recovery plan using ONLY the allowed tool names provided.
Every action must have is_simulated=True, clear description, rationale, and risk_level (Low, Medium, or High).
Never invent shell commands or external tools outside the registry."""


class ResolutionAgent:
    """Selects safe simulated recovery tools and builds an approval-ready ResolutionPlan."""

    def __init__(self, llm: Optional[Any] = None, allow_env_llm: bool = True) -> None:
        if llm is not None:
            self.llm = llm
        elif allow_env_llm:
            self.llm = get_gemini_llm(temperature=0.1)
        else:
            self.llm = None

    def plan(
        self,
        incident: IncidentInput,
        triage: Optional[TriageResult] = None,
        investigation: Optional[InvestigationResult] = None,
        knowledge: Optional[KnowledgeResult] = None,
    ) -> ResolutionPlan:
        """Generate a structured ResolutionPlan with safe simulated recovery actions."""
        if self.llm is not None:
            try:
                structured_llm = self.llm.with_structured_output(ResolutionPlan)
                tools_desc = "\n".join(
                    f"- {t['name']}: {t['description']}" for t in list_available_tools()
                )
                kb_steps = (
                    "\n".join(f"- {s}" for s in knowledge.recommended_procedures)
                    if knowledge
                    else "None"
                )
                rc_list = (
                    ", ".join(investigation.root_cause_candidates)
                    if investigation
                    else "Unknown"
                )
                messages = [
                    SystemMessage(content=_RESOLUTION_SYSTEM_PROMPT),
                    HumanMessage(
                        content=(
                            f"Incident: {incident.title}\n"
                            f"Affected Service: {incident.affected_service or 'app-service'}\n"
                            f"Category: {triage.category if triage else 'General'}\n"
                            f"Root Cause Candidates: {rc_list}\n"
                            f"Retrieved Runbook Procedures:\n{kb_steps}\n\n"
                            f"Allowed Tools:\n{tools_desc}"
                        )
                    ),
                ]
                plan = structured_llm.invoke(messages)
                if isinstance(plan, ResolutionPlan):
                    valid_actions = [
                        a.model_copy(update={"is_simulated": True})
                        for a in plan.proposed_actions
                        if a.tool_name in RECOVERY_TOOL_REGISTRY
                    ]
                    if valid_actions:
                        return plan.model_copy(
                            update={
                                "proposed_actions": valid_actions,
                                "analysis_mode": "gemini_llm",
                            }
                        )
            except Exception as exc:
                logger.warning(
                    "Gemini LLM resolution planning failed for %s (%s); using rule-based fallback.",
                    incident.incident_id,
                    exc,
                )

        return self._rule_based_plan(incident, triage, investigation)

    @staticmethod
    def _rule_based_plan(
        incident: IncidentInput,
        triage: Optional[TriageResult],
        investigation: Optional[InvestigationResult],
    ) -> ResolutionPlan:
        service = incident.affected_service or "primary-app-service"
        category = triage.category if triage else "General / Service Degradation"
        patterns = set(investigation.abnormal_patterns) if investigation else set()
        actions: List[ProposedAction] = []

        if "Storage / Disk" in category or "Disk / Storage Full" in patterns or "Critical Disk Capacity" in patterns:
            actions.append(
                ProposedAction(
                    action_id="act-1",
                    tool_name="rotate_and_compress_logs",
                    tool_args={"service_name": service, "target_partition": "/var/log"},
                    description=f"Rotate and compress old logs for '{service}' on /var/log.",
                    rationale="Reclaim disk space to resolve ENOSPC write failures.",
                    risk_level="Low",
                    is_simulated=True,
                )
            )

        if "Memory / RAM" in category or "Memory / OOM Pressure" in patterns or "High Memory / RAM Pressure" in patterns:
            actions.append(
                ProposedAction(
                    action_id=f"act-{len(actions) + 1}",
                    tool_name="clear_application_cache",
                    tool_args={"service_name": service, "scope": "non_critical"},
                    description=f"Clear non-critical in-memory cache for '{service}'.",
                    rationale="Relieve RAM pressure and prevent further OOM worker kills.",
                    risk_level="Low",
                    is_simulated=True,
                )
            )

        if "Database / Connection Failure" in patterns or "HTTP 5xx Server Error" in patterns or "Application / HTTP" in category:
            actions.append(
                ProposedAction(
                    action_id=f"act-{len(actions) + 1}",
                    tool_name="recycle_db_connection_pool",
                    tool_args={"service_name": service, "max_idle_seconds": 30},
                    description=f"Recycle stale database connections for '{service}'.",
                    rationale="Clear exhausted or deadlocked DB pool connections causing HTTP 5xx.",
                    risk_level="Low",
                    is_simulated=True,
                )
            )

        if "Compute / CPU" in category or "Elevated CPU Utilization" in patterns or "CPU / Thread Saturation" in patterns:
            actions.append(
                ProposedAction(
                    action_id=f"act-{len(actions) + 1}",
                    tool_name="apply_rate_limit_mitigation",
                    tool_args={"service_name": service, "requests_per_second": 100},
                    description=f"Apply protective rate limiting (100 req/s) on '{service}'.",
                    rationale="Reduce CPU thread contention while workers stabilize.",
                    risk_level="Medium",
                    is_simulated=True,
                )
            )

        # Always include a safe graceful worker restart if no specific action matched or for HTTP/worker recovery
        if not actions or "Application / HTTP" in category or "Memory / RAM" in category:
            actions.append(
                ProposedAction(
                    action_id=f"act-{len(actions) + 1}",
                    tool_name="restart_service_worker",
                    tool_args={"service_name": service, "graceful": True},
                    description=f"Gracefully restart worker pool for '{service}'.",
                    rationale="Drain stuck threads and reinitialize clean worker processes.",
                    risk_level="Medium",
                    is_simulated=True,
                )
            )

        return ResolutionPlan(
            plan_summary=f"Proposed {len(actions)} safe simulated recovery action(s) for '{service}' ({category}).",
            proposed_actions=actions,
            expected_impact="Restore HTTP 200 health and normalize CPU/RAM/disk/latency metrics.",
            rollback_notes="All actions are simulated and non-destructive; no host state is altered.",
            analysis_mode="rule_based_fallback",
        )


def resolution_plan_node(state: AgentOpsState) -> Dict[str, Any]:
    """LangGraph node: generates the recovery plan before human approval."""
    agent = ResolutionAgent()
    plan = agent.plan(
        incident=state.incident,
        triage=state.triage,
        investigation=state.investigation,
        knowledge=state.knowledge,
    )
    logger.info(
        "Resolution plan ready for %s: %d simulated action(s) (%s)",
        state.incident.incident_id,
        len(plan.proposed_actions),
        plan.analysis_mode,
    )
    step = WorkflowStepLog(
        step_name="resolution_plan",
        agent_name="Resolution Agent",
        status="completed",
        summary=plan.plan_summary,
        analysis_mode=plan.analysis_mode,
        details=plan.model_dump(),
    )
    return {
        "resolution": plan,
        "approval_status": "pending",
        "current_stage": "awaiting_approval",
        "execution_history": [step],
    }


def human_approval_node(state: AgentOpsState) -> Dict[str, Any]:
    """LangGraph interrupt node requesting explicit human approval before execution."""
    plan = state.resolution
    payload = {
        "incident_id": state.incident.incident_id,
        "title": state.incident.title,
        "plan_summary": plan.plan_summary if plan else "No plan",
        "proposed_actions": [a.model_dump() for a in plan.proposed_actions] if plan else [],
        "is_simulated": True,
    }
    decision = interrupt(payload)

    approved = bool(decision.get("approved", False)) if isinstance(decision, dict) else bool(decision)
    reviewer = decision.get("reviewer", "operator") if isinstance(decision, dict) else "operator"
    notes = decision.get("notes", "") if isinstance(decision, dict) else ""

    status_str = "approved" if approved else "rejected"
    logger.info(
        "Human approval decision for %s: %s (reviewer=%s)",
        state.incident.incident_id,
        status_str,
        reviewer,
    )
    step = WorkflowStepLog(
        step_name="human_approval",
        agent_name="Human Approval Gate",
        status=status_str,
        summary=f"Recovery plan {status_str} by {reviewer}." + (f" Notes: {notes}" if notes else ""),
        analysis_mode="human_in_the_loop",
        details={"approved": approved, "reviewer": reviewer, "notes": notes},
    )
    return {
        "approval_status": status_str,
        "approval_notes": notes,
        "current_stage": "approved" if approved else "rejected",
        "escalated": not approved,
        "execution_history": [step],
    }


def execute_resolution_node(state: AgentOpsState) -> Dict[str, Any]:
    """LangGraph node: executes approved simulated recovery tools."""
    if state.approval_status != "approved" or state.resolution is None:
        return {
            "current_stage": "rejected",
            "execution_results": [],
        }

    results: List[ToolExecutionResult] = []
    for action in state.resolution.proposed_actions:
        res = execute_simulated_recovery_tool(
            action_id=action.action_id,
            tool_name=action.tool_name,
            tool_args=action.tool_args,
        )
        results.append(res)

    step = WorkflowStepLog(
        step_name="execute_resolution",
        agent_name="Resolution Agent (Execution)",
        status="completed",
        summary=f"Executed {len(results)} simulated recovery action(s).",
        analysis_mode="simulated_tools",
        details={"results": [r.model_dump() for r in results]},
    )
    return {
        "execution_results": results,
        "current_stage": "executed",
        "execution_history": [step],
    }
