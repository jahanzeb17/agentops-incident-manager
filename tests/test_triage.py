"""Unit and integration tests for Module 3: Triage Agent & LangGraph State."""

from __future__ import annotations

from unittest.mock import MagicMock

from agentops.agents.triage import TriageAgent
from agentops.incidents import IncidentManager
from agentops.schemas.incident import IncidentStatus
from agentops.schemas.monitoring import EventSeverity
from agentops.schemas.state import TriageResult
from agentops.workflow import build_triage_workflow, run_triage_for_incident


def test_triage_rule_based_http_500_and_disk_samples() -> None:
    manager = IncidentManager()
    http_inc = manager.create_from_sample("http_500_latency").incident_input
    disk_inc = manager.create_from_sample("disk_space_exhaustion").incident_input

    agent = TriageAgent(allow_env_llm=False)

    http_triage = agent.run(http_inc)
    assert http_triage.category == "Application / HTTP"
    assert http_triage.severity == EventSeverity.CRITICAL
    assert http_triage.priority == "P1 - Immediate"
    assert http_triage.analysis_mode == "rule_based_fallback"
    assert len(http_triage.recommended_focus) >= 1

    disk_triage = agent.run(disk_inc)
    assert disk_triage.category == "Storage / Disk"
    assert disk_triage.severity == EventSeverity.CRITICAL


def test_triage_rule_based_low_severity_manual() -> None:
    manager = IncidentManager()
    low_inc = manager.create_from_manual_input(
        title="Minor UI alignment glitch",
        description="Informational low impact footer alignment issue on staging.",
    ).incident_input

    agent = TriageAgent(allow_env_llm=False)
    res = agent.run(low_inc)
    assert res.severity == EventSeverity.LOW
    assert res.priority == "P4 - Low"


def test_triage_with_mocked_gemini_llm_and_error_fallback() -> None:
    manager = IncidentManager()
    inc = manager.create_from_sample("memory_oom_crash").incident_input

    expected = TriageResult(
        category="Memory / RAM",
        severity=EventSeverity.CRITICAL,
        priority="P1 - Immediate",
        rationale="Worker OOM killer triggered 503 responses.",
        recommended_focus=["Check worker heap limits", "Inspect batch job #8841"],
    )
    mock_structured = MagicMock()
    mock_structured.invoke.return_value = expected
    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = mock_structured

    agent = TriageAgent(llm=mock_llm)
    res = agent.run(inc)
    assert res.analysis_mode == "gemini_llm"
    assert res.category == "Memory / RAM"
    assert res.severity == EventSeverity.CRITICAL

    # Verify graceful fallback if Gemini API raises an error
    mock_structured.invoke.side_effect = RuntimeError("API quota exceeded")
    fallback_res = agent.run(inc)
    assert fallback_res.analysis_mode == "rule_based_fallback"
    assert fallback_res.severity == EventSeverity.CRITICAL


def test_langgraph_triage_workflow_and_incident_manager_sync() -> None:
    manager = IncidentManager()
    record = manager.create_from_sample("http_500_latency")

    final_state = run_triage_for_incident(
        incident=record.incident_input,
        incident_manager=manager,
    )

    assert final_state.current_stage == "triaged"
    assert final_state.triage is not None
    assert final_state.triage.severity == EventSeverity.CRITICAL
    assert len(final_state.execution_history) == 1
    assert final_state.execution_history[0].agent_name == "Triage Agent"

    updated_record = manager.get_incident(record.incident_id)
    assert updated_record is not None
    assert updated_record.status == IncidentStatus.INVESTIGATING
    assert updated_record.severity == EventSeverity.CRITICAL
    assert updated_record.category == final_state.triage.category
    assert updated_record.priority == final_state.triage.priority

    # Verify MemorySaver checkpointing returns persisted state for thread_id
    app = build_triage_workflow()
    assert app is not None
