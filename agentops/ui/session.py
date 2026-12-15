"""Streamlit session_state initialization and workflow helper actions."""

from __future__ import annotations

from typing import Optional

import streamlit as st
from langgraph.checkpoint.memory import MemorySaver

from agentops.config import get_secret
from agentops.incidents import IncidentManager
from agentops.knowledge import KnowledgeBaseManager
from agentops.monitoring import MonitoringService
from agentops.schemas.incident import IncidentInput
from agentops.workflow import resume_full_workflow, start_full_workflow


def init_session_state() -> None:
    """Initialize persistent in-session services and workflow state safely."""
    if "monitoring_service" not in st.session_state:
        st.session_state.monitoring_service = MonitoringService()
    if "incident_manager" not in st.session_state:
        st.session_state.incident_manager = IncidentManager()
    if "knowledge_base" not in st.session_state:
        st.session_state.knowledge_base = KnowledgeBaseManager(
            use_gemini_embeddings=True,
            seed_builtin=True,
        )
    if "checkpointer" not in st.session_state:
        st.session_state.checkpointer = MemorySaver()
    if "workflow_states" not in st.session_state:
        st.session_state.workflow_states = {}
    if "pending_interrupts" not in st.session_state:
        st.session_state.pending_interrupts = {}
    if "selected_incident_id" not in st.session_state:
        st.session_state.selected_incident_id = None
    if "active_page" not in st.session_state:
        st.session_state.active_page = "Overview Dashboard"


def is_gemini_configured() -> bool:
    """Check whether a non-placeholder GEMINI_API_KEY is available."""
    key = get_secret("GEMINI_API_KEY")
    return bool(key and key.strip() != "your-gemini-api-key-here" and len(key.strip()) > 10)


def go_to_page(page_name: str) -> None:
    """Navigate cleanly to a target page and trigger rerun."""
    st.session_state.active_page = page_name
    st.rerun()


def trigger_workflow(
    incident: IncidentInput,
    max_retries: int = 2,
    simulated_post_check_healthy: bool = True,
) -> None:
    """Run the LangGraph 5-agent workflow up to the human approval interrupt."""
    state, interrupt_payload = start_full_workflow(
        incident=incident,
        checkpointer=st.session_state.checkpointer,
        incident_manager=st.session_state.incident_manager,
        max_retries=max_retries,
        simulated_post_check_healthy=simulated_post_check_healthy,
    )
    st.session_state.workflow_states[incident.incident_id] = state
    if interrupt_payload is not None:
        st.session_state.pending_interrupts[incident.incident_id] = interrupt_payload
    else:
        st.session_state.pending_interrupts.pop(incident.incident_id, None)
    st.session_state.selected_incident_id = incident.incident_id


def submit_approval_decision(
    incident_id: str,
    approved: bool,
    reviewer: str = "operator",
    notes: str = "",
) -> Optional[object]:
    """Resume an interrupted workflow with human approval or rejection."""
    state, next_interrupt = resume_full_workflow(
        incident_id=incident_id,
        checkpointer=st.session_state.checkpointer,
        approved=approved,
        reviewer=reviewer,
        notes=notes,
        incident_manager=st.session_state.incident_manager,
    )
    st.session_state.workflow_states[incident_id] = state
    if next_interrupt is not None:
        st.session_state.pending_interrupts[incident_id] = next_interrupt
    else:
        st.session_state.pending_interrupts.pop(incident_id, None)
    return state
