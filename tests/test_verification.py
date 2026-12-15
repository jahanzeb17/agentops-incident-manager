"""Unit and integration tests for Module 7: Verification Agent & Full End-to-End Workflow."""

from __future__ import annotations

from langgraph.checkpoint.memory import MemorySaver

from agentops.agents.verification import VerificationAgent
from agentops.incidents import IncidentManager
from agentops.schemas.incident import IncidentStatus
from agentops.schemas.state import AgentOpsState
from agentops.workflow import resume_full_workflow, start_full_workflow


def test_verification_agent_compares_before_and_after_metrics() -> None:
    manager = IncidentManager()
    inc = manager.create_from_sample("http_500_latency").incident_input

    state = AgentOpsState(incident=inc, simulated_post_check_healthy=True)
    agent = VerificationAgent()
    result = agent.verify(state)

    assert result.is_resolved is True
    assert result.status_label == "Resolved"
    assert result.is_simulated is True
    assert len(result.comparisons) >= 4
    http_cmp = next(c for c in result.comparisons if c.metric_name == "HTTP Status")
    assert http_cmp.before_value == "500"
    assert http_cmp.after_value == "200"
    assert http_cmp.improved is True


def test_full_workflow_happy_path_end_to_end() -> None:
    manager = IncidentManager()
    record = manager.create_from_sample("http_500_latency")
    checkpointer = MemorySaver()

    paused_state, interrupt_payload = start_full_workflow(
        incident=record.incident_input,
        checkpointer=checkpointer,
        incident_manager=manager,
        simulated_post_check_healthy=True,
    )
    assert interrupt_payload is not None
    assert manager.get_incident(record.incident_id).status == IncidentStatus.AWAITING_APPROVAL

    final_state, next_interrupt = resume_full_workflow(
        incident_id=record.incident_id,
        checkpointer=checkpointer,
        approved=True,
        reviewer="sre-admin",
        notes="Looks safe",
        incident_manager=manager,
    )
    assert next_interrupt is None
    assert final_state.is_resolved is True
    assert final_state.escalated is False
    assert final_state.current_stage == "completed"
    assert final_state.verification is not None
    assert final_state.final_report is not None
    assert final_state.final_report.final_status == "Resolved"
    assert manager.get_incident(record.incident_id).status == IncidentStatus.RESOLVED

    # Verify all 5 agents + approval + report ran in execution_history
    agents_run = {step.agent_name for step in final_state.execution_history}
    assert "Triage Agent" in agents_run
    assert "Investigation Agent" in agents_run
    assert "Knowledge Agent" in agents_run
    assert "Resolution Agent" in agents_run
    assert "Human Approval Gate" in agents_run
    assert "Verification Agent" in agents_run
    assert "Report Generator" in agents_run


def test_full_workflow_retry_loop_and_escalation_on_failed_verification() -> None:
    manager = IncidentManager()
    record = manager.create_from_sample("http_500_latency")
    checkpointer = MemorySaver()

    # Start with simulated_post_check_healthy=False and max_retries=1 to force retry -> escalation
    _, interrupt1 = start_full_workflow(
        incident=record.incident_input,
        checkpointer=checkpointer,
        incident_manager=manager,
        max_retries=1,
        simulated_post_check_healthy=False,
    )
    assert interrupt1 is not None

    # First approval -> fails verification -> routes back to investigation -> pauses at human_approval again
    retry_state, interrupt2 = resume_full_workflow(
        incident_id=record.incident_id,
        checkpointer=checkpointer,
        approved=True,
        reviewer="sre-admin",
        notes="Attempt 1",
        incident_manager=manager,
    )
    assert interrupt2 is not None
    assert retry_state.retry_count == 1
    assert manager.get_incident(record.incident_id).status == IncidentStatus.AWAITING_APPROVAL

    # Second approval -> fails verification again -> max_retries reached -> escalates & generates report
    final_state, interrupt3 = resume_full_workflow(
        incident_id=record.incident_id,
        checkpointer=checkpointer,
        approved=True,
        reviewer="sre-admin",
        notes="Attempt 2",
        incident_manager=manager,
    )
    assert interrupt3 is None
    assert final_state.is_resolved is False
    assert final_state.escalated is True
    assert final_state.current_stage == "completed"
    assert final_state.final_report is not None
    assert final_state.final_report.escalated is True
    assert manager.get_incident(record.incident_id).status == IncidentStatus.ESCALATED
