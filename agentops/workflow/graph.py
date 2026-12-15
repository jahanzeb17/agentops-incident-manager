"""LangGraph StateGraph builder and execution helpers (complete 5-agent workflow)."""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from agentops.agents.investigation import investigation_node
from agentops.agents.knowledge import knowledge_node
from agentops.agents.resolution import (
    execute_resolution_node,
    human_approval_node,
    resolution_plan_node,
)
from agentops.agents.triage import triage_node
from agentops.agents.verification import final_report_node, verification_node
from agentops.incidents.manager import IncidentManager
from agentops.schemas.incident import IncidentInput, IncidentStatus
from agentops.schemas.state import AgentOpsState


def build_triage_workflow(checkpointer: Optional[MemorySaver] = None):
    """Build and compile the Module 3 LangGraph workflow (START -> triage -> END)."""
    graph = StateGraph(AgentOpsState)
    graph.add_node("triage", triage_node)
    graph.add_edge(START, "triage")
    graph.add_edge("triage", END)
    return graph.compile(checkpointer=checkpointer or MemorySaver())


def build_investigation_workflow(checkpointer: Optional[MemorySaver] = None):
    """Build and compile the Module 4 LangGraph workflow (START -> triage -> investigation -> END)."""
    graph = StateGraph(AgentOpsState)
    graph.add_node("triage", triage_node)
    graph.add_node("investigation", investigation_node)
    graph.add_edge(START, "triage")
    graph.add_edge("triage", "investigation")
    graph.add_edge("investigation", END)
    return graph.compile(checkpointer=checkpointer or MemorySaver())


def build_knowledge_workflow(checkpointer: Optional[MemorySaver] = None):
    """Build and compile the Module 5 LangGraph workflow."""
    graph = StateGraph(AgentOpsState)
    graph.add_node("triage", triage_node)
    graph.add_node("investigation", investigation_node)
    graph.add_node("knowledge", knowledge_node)
    graph.add_edge(START, "triage")
    graph.add_edge("triage", "investigation")
    graph.add_edge("investigation", "knowledge")
    graph.add_edge("knowledge", END)
    return graph.compile(checkpointer=checkpointer or MemorySaver())


def _route_after_approval(state: AgentOpsState) -> str:
    return "execute_resolution" if state.approval_status == "approved" else END


def build_resolution_workflow(checkpointer: Optional[MemorySaver] = None):
    """Build and compile the Module 6 workflow with human-in-the-loop interrupt."""
    graph = StateGraph(AgentOpsState)
    graph.add_node("triage", triage_node)
    graph.add_node("investigation", investigation_node)
    graph.add_node("knowledge", knowledge_node)
    graph.add_node("resolution_plan", resolution_plan_node)
    graph.add_node("human_approval", human_approval_node)
    graph.add_node("execute_resolution", execute_resolution_node)

    graph.add_edge(START, "triage")
    graph.add_edge("triage", "investigation")
    graph.add_edge("investigation", "knowledge")
    graph.add_edge("knowledge", "resolution_plan")
    graph.add_edge("resolution_plan", "human_approval")
    graph.add_conditional_edges(
        "human_approval",
        _route_after_approval,
        {"execute_resolution": "execute_resolution", END: END},
    )
    graph.add_edge("execute_resolution", END)
    return graph.compile(checkpointer=checkpointer or MemorySaver())


def _route_after_approval_full(state: AgentOpsState) -> str:
    return "execute_resolution" if state.approval_status == "approved" else "final_report"


def _route_after_verification(state: AgentOpsState) -> str:
    if state.is_resolved or state.escalated:
        return "final_report"
    return "investigation"


def build_full_workflow(checkpointer: Optional[MemorySaver] = None):
    """Build and compile the complete Module 7 5-agent LangGraph workflow with retry & report."""
    graph = StateGraph(AgentOpsState)
    graph.add_node("triage", triage_node)
    graph.add_node("investigation", investigation_node)
    graph.add_node("knowledge", knowledge_node)
    graph.add_node("resolution_plan", resolution_plan_node)
    graph.add_node("human_approval", human_approval_node)
    graph.add_node("execute_resolution", execute_resolution_node)
    graph.add_node("verification", verification_node)
    graph.add_node("final_report", final_report_node)

    graph.add_edge(START, "triage")
    graph.add_edge("triage", "investigation")
    graph.add_edge("investigation", "knowledge")
    graph.add_edge("knowledge", "resolution_plan")
    graph.add_edge("resolution_plan", "human_approval")
    graph.add_conditional_edges(
        "human_approval",
        _route_after_approval_full,
        {"execute_resolution": "execute_resolution", "final_report": "final_report"},
    )
    graph.add_edge("execute_resolution", "verification")
    graph.add_conditional_edges(
        "verification",
        _route_after_verification,
        {"final_report": "final_report", "investigation": "investigation"},
    )
    graph.add_edge("final_report", END)
    return graph.compile(checkpointer=checkpointer or MemorySaver())


def _sync_triage_to_manager(
    incident_id: str,
    final_state: AgentOpsState,
    incident_manager: Optional[IncidentManager],
) -> None:
    if incident_manager is not None and final_state.triage is not None:
        if incident_manager.get_incident(incident_id) is not None:
            incident_manager.update_status(
                incident_id,
                status=IncidentStatus.INVESTIGATING,
                severity=final_state.triage.severity,
                category=final_state.triage.category,
                priority=final_state.triage.priority,
            )


def run_triage_for_incident(
    incident: IncidentInput,
    incident_manager: Optional[IncidentManager] = None,
    thread_id: Optional[str] = None,
) -> AgentOpsState:
    app = build_triage_workflow()
    config = {"configurable": {"thread_id": thread_id or incident.incident_id}}
    raw_state = app.invoke(AgentOpsState(incident=incident), config=config)
    final_state = AgentOpsState.model_validate(raw_state)
    _sync_triage_to_manager(incident.incident_id, final_state, incident_manager)
    return final_state


def run_investigation_for_incident(
    incident: IncidentInput,
    incident_manager: Optional[IncidentManager] = None,
    thread_id: Optional[str] = None,
) -> AgentOpsState:
    app = build_investigation_workflow()
    config = {"configurable": {"thread_id": thread_id or incident.incident_id}}
    raw_state = app.invoke(AgentOpsState(incident=incident), config=config)
    final_state = AgentOpsState.model_validate(raw_state)
    _sync_triage_to_manager(incident.incident_id, final_state, incident_manager)
    return final_state


def run_knowledge_for_incident(
    incident: IncidentInput,
    incident_manager: Optional[IncidentManager] = None,
    thread_id: Optional[str] = None,
) -> AgentOpsState:
    app = build_knowledge_workflow()
    config = {"configurable": {"thread_id": thread_id or incident.incident_id}}
    raw_state = app.invoke(AgentOpsState(incident=incident), config=config)
    final_state = AgentOpsState.model_validate(raw_state)
    _sync_triage_to_manager(incident.incident_id, final_state, incident_manager)
    return final_state


def start_resolution_workflow(
    incident: IncidentInput,
    checkpointer: MemorySaver,
    incident_manager: Optional[IncidentManager] = None,
    thread_id: Optional[str] = None,
) -> Tuple[AgentOpsState, Optional[Dict[str, Any]]]:
    app = build_resolution_workflow(checkpointer=checkpointer)
    config = {"configurable": {"thread_id": thread_id or incident.incident_id}}
    raw_state = app.invoke(AgentOpsState(incident=incident), config=config)
    interrupts = raw_state.get("__interrupt__", [])
    interrupt_payload = interrupts[0].value if interrupts else None
    state = AgentOpsState.model_validate(raw_state)

    if incident_manager is not None and incident_manager.get_incident(incident.incident_id) is not None:
        incident_manager.update_status(
            incident.incident_id,
            status=IncidentStatus.AWAITING_APPROVAL if interrupt_payload else IncidentStatus.INVESTIGATING,
            severity=state.triage.severity if state.triage else None,
            category=state.triage.category if state.triage else None,
            priority=state.triage.priority if state.triage else None,
        )
    return state, interrupt_payload


def resume_resolution_workflow(
    incident_id: str,
    checkpointer: MemorySaver,
    approved: bool,
    reviewer: str = "operator",
    notes: str = "",
    incident_manager: Optional[IncidentManager] = None,
    thread_id: Optional[str] = None,
) -> AgentOpsState:
    app = build_resolution_workflow(checkpointer=checkpointer)
    config = {"configurable": {"thread_id": thread_id or incident_id}}
    raw_state = app.invoke(
        Command(resume={"approved": approved, "reviewer": reviewer, "notes": notes}),
        config=config,
    )
    final_state = AgentOpsState.model_validate(raw_state)

    if incident_manager is not None and incident_manager.get_incident(incident_id) is not None:
        if approved:
            incident_manager.update_status(
                incident_id,
                status=IncidentStatus.INVESTIGATING,
                resolution_summary=f"Approved by {reviewer}; {len(final_state.execution_results)} simulated action(s) executed.",
            )
        else:
            incident_manager.update_status(
                incident_id,
                status=IncidentStatus.ESCALATED,
                resolution_summary=f"Rejected by {reviewer}. {notes}".strip(),
            )
    return final_state


def _sync_full_workflow_to_manager(
    incident_id: str,
    state: AgentOpsState,
    interrupt_payload: Optional[Dict[str, Any]],
    incident_manager: Optional[IncidentManager],
) -> None:
    if incident_manager is None or incident_manager.get_incident(incident_id) is None:
        return
    if interrupt_payload is not None:
        status = IncidentStatus.AWAITING_APPROVAL
    elif state.is_resolved:
        status = IncidentStatus.RESOLVED
    elif state.escalated or state.approval_status == "rejected":
        status = IncidentStatus.ESCALATED
    else:
        status = IncidentStatus.INVESTIGATING

    incident_manager.update_status(
        incident_id,
        status=status,
        severity=state.triage.severity if state.triage else None,
        category=state.triage.category if state.triage else None,
        priority=state.triage.priority if state.triage else None,
        resolution_summary=state.final_report.verification_summary if state.final_report else None,
    )


def start_full_workflow(
    incident: IncidentInput,
    checkpointer: MemorySaver,
    incident_manager: Optional[IncidentManager] = None,
    thread_id: Optional[str] = None,
    max_retries: int = 2,
    simulated_post_check_healthy: bool = True,
) -> Tuple[AgentOpsState, Optional[Dict[str, Any]]]:
    """Start the complete 5-agent workflow until it pauses for human approval."""
    app = build_full_workflow(checkpointer=checkpointer)
    config = {"configurable": {"thread_id": thread_id or incident.incident_id}}
    initial = AgentOpsState(
        incident=incident,
        max_retries=max_retries,
        simulated_post_check_healthy=simulated_post_check_healthy,
    )
    raw_state = app.invoke(initial, config=config)
    interrupts = raw_state.get("__interrupt__", [])
    interrupt_payload = interrupts[0].value if interrupts else None
    state = AgentOpsState.model_validate(raw_state)
    _sync_full_workflow_to_manager(incident.incident_id, state, interrupt_payload, incident_manager)
    return state, interrupt_payload


def resume_full_workflow(
    incident_id: str,
    checkpointer: MemorySaver,
    approved: bool,
    reviewer: str = "operator",
    notes: str = "",
    incident_manager: Optional[IncidentManager] = None,
    thread_id: Optional[str] = None,
) -> Tuple[AgentOpsState, Optional[Dict[str, Any]]]:
    """Resume the complete 5-agent workflow (returns state + optional new interrupt on retry)."""
    app = build_full_workflow(checkpointer=checkpointer)
    config = {"configurable": {"thread_id": thread_id or incident_id}}
    raw_state = app.invoke(
        Command(resume={"approved": approved, "reviewer": reviewer, "notes": notes}),
        config=config,
    )
    interrupts = raw_state.get("__interrupt__", [])
    interrupt_payload = interrupts[0].value if interrupts else None
    state = AgentOpsState.model_validate(raw_state)
    _sync_full_workflow_to_manager(incident_id, state, interrupt_payload, incident_manager)
    return state, interrupt_payload
