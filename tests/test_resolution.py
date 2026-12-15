"""Unit and integration tests for Module 6: Resolution Agent and Human Approval."""

from __future__ import annotations

from unittest.mock import MagicMock

from langgraph.checkpoint.memory import MemorySaver

from agentops.agents.resolution import ResolutionAgent
from agentops.incidents import IncidentManager
from agentops.schemas.incident import IncidentStatus
from agentops.schemas.state import ProposedAction, ResolutionPlan
from agentops.tools import execute_simulated_recovery_tool
from agentops.workflow import resume_resolution_workflow, start_resolution_workflow


def test_simulated_recovery_tools_validate_and_mark_simulated() -> None:
    ok_res = execute_simulated_recovery_tool(
        action_id="act-1",
        tool_name="recycle_db_connection_pool",
        tool_args={"service_name": "web-api", "max_idle_seconds": 30},
    )
    assert ok_res.status == "executed_simulated"
    assert ok_res.is_simulated is True
    assert "[SIMULATED]" in ok_res.output_message

    bad_tool = execute_simulated_recovery_tool("act-2", "rm_rf_root", {"service_name": "x"})
    assert bad_tool.status == "failed"

    bad_args = execute_simulated_recovery_tool("act-3", "recycle_db_connection_pool", {"service_name": ""})
    assert bad_args.status == "failed"


def test_resolution_agent_plan_rule_based_and_mocked_llm() -> None:
    manager = IncidentManager()
    inc = manager.create_from_sample("http_500_latency").incident_input

    agent = ResolutionAgent(allow_env_llm=False)
    plan = agent.plan(inc)
    assert plan.analysis_mode == "rule_based_fallback"
    assert len(plan.proposed_actions) >= 1
    assert all(a.is_simulated for a in plan.proposed_actions)

    # Mocked Gemini LLM filtering invalid tool names safely
    mock_plan = ResolutionPlan(
        plan_summary="Recycle DB pool",
        proposed_actions=[
            ProposedAction(
                action_id="a1",
                tool_name="recycle_db_connection_pool",
                tool_args={"service_name": "web-api-gateway"},
                description="Recycle DB pool",
                rationale="Clear exhausted connections",
                risk_level="Low",
            )
        ],
        expected_impact="HTTP 200 restored",
        rollback_notes="Simulated only",
    )
    mock_structured = MagicMock()
    mock_structured.invoke.return_value = mock_plan
    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = mock_structured

    llm_agent = ResolutionAgent(llm=mock_llm)
    llm_plan = llm_agent.plan(inc)
    assert llm_plan.analysis_mode == "gemini_llm"
    assert llm_plan.proposed_actions[0].tool_name == "recycle_db_connection_pool"


def test_langgraph_interrupt_approve_and_execute() -> None:
    manager = IncidentManager()
    record = manager.create_from_sample("http_500_latency")
    checkpointer = MemorySaver()

    paused_state, interrupt_payload = start_resolution_workflow(
        incident=record.incident_input,
        checkpointer=checkpointer,
        incident_manager=manager,
    )
    assert interrupt_payload is not None
    assert paused_state.current_stage == "awaiting_approval"
    assert paused_state.resolution is not None
    assert manager.get_incident(record.incident_id).status == IncidentStatus.AWAITING_APPROVAL

    resumed_state = resume_resolution_workflow(
        incident_id=record.incident_id,
        checkpointer=checkpointer,
        approved=True,
        reviewer="sre-lead",
        notes="Approved for simulated execution",
        incident_manager=manager,
    )
    assert resumed_state.approval_status == "approved"
    assert resumed_state.current_stage == "executed"
    assert len(resumed_state.execution_results) >= 1
    assert all(r.status == "executed_simulated" and r.is_simulated for r in resumed_state.execution_results)


def test_langgraph_interrupt_reject_skips_execution() -> None:
    manager = IncidentManager()
    record = manager.create_from_sample("memory_oom_crash")
    checkpointer = MemorySaver()

    _, interrupt_payload = start_resolution_workflow(
        incident=record.incident_input,
        checkpointer=checkpointer,
        incident_manager=manager,
    )
    assert interrupt_payload is not None

    rejected_state = resume_resolution_workflow(
        incident_id=record.incident_id,
        checkpointer=checkpointer,
        approved=False,
        reviewer="oncall-eng",
        notes="Hold off during peak traffic",
        incident_manager=manager,
    )
    assert rejected_state.approval_status == "rejected"
    assert rejected_state.current_stage == "rejected"
    assert rejected_state.escalated is True
    assert rejected_state.execution_results == []
    assert manager.get_incident(record.incident_id).status == IncidentStatus.ESCALATED
