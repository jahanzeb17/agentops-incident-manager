"""Unit and integration tests for Module 4: Investigation Agent."""

from __future__ import annotations

from unittest.mock import MagicMock

from agentops.agents.investigation import InvestigationAgent
from agentops.incidents import IncidentManager
from agentops.schemas.incident import IncidentStatus
from agentops.schemas.state import EvidenceItem, InvestigationResult
from agentops.workflow import run_investigation_for_incident


def test_investigation_rule_based_separates_facts_from_hypotheses() -> None:
    manager = IncidentManager()
    inc = manager.create_from_sample("http_500_latency").incident_input

    agent = InvestigationAgent(allow_env_llm=False)
    res = agent.run(inc)

    assert res.analysis_mode == "rule_based_fallback"
    assert len(res.confirmed_findings) >= 2
    assert len(res.hypotheses) >= 1
    assert len(res.root_cause_candidates) >= 1
    assert len(res.supporting_evidence) >= 2
    assert any("HTTP" in pat for pat in res.abnormal_patterns)
    assert any("Database connection pool exhaustion" in rc for rc in res.root_cause_candidates)


def test_investigation_rule_based_manual_only_input() -> None:
    manager = IncidentManager()
    inc = manager.create_from_manual_input(
        title="Checkout latency spike",
        description="Users report 10-second checkout delays.",
        affected_service="checkout-api",
    ).incident_input

    agent = InvestigationAgent(allow_env_llm=False)
    res = agent.run(inc)

    assert len(res.confirmed_findings) == 1
    assert "User-reported symptom" in res.confirmed_findings[0]
    assert len(res.hypotheses) >= 1
    assert "live metrics/logs are needed" in res.hypotheses[0]


def test_investigation_with_mocked_gemini_llm_and_error_fallback() -> None:
    manager = IncidentManager()
    inc = manager.create_from_sample("memory_oom_crash").incident_input

    mocked = InvestigationResult(
        abnormal_patterns=["Memory / OOM Pressure", "HTTP 503"],
        confirmed_findings=["RAM at 94.6%", "Log shows MemoryError"],
        hypotheses=["Batch job #8841 cache is unbounded"],
        root_cause_candidates=["Unbounded in-memory cache in async-worker-pool"],
        supporting_evidence=[
            EvidenceItem(source="metrics", observation="RAM=94.6%", severity_hint="critical")
        ],
        investigation_summary="Confirmed OOM pressure; suspect unbounded cache.",
    )
    mock_structured = MagicMock()
    mock_structured.invoke.return_value = mocked
    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = mock_structured

    agent = InvestigationAgent(llm=mock_llm)
    res = agent.run(inc)
    assert res.analysis_mode == "gemini_llm"
    assert res.confirmed_findings == ["RAM at 94.6%", "Log shows MemoryError"]

    # Fallback on LLM exception
    mock_structured.invoke.side_effect = RuntimeError("Timeout")
    fallback = agent.run(inc)
    assert fallback.analysis_mode == "rule_based_fallback"
    assert len(fallback.confirmed_findings) >= 1


def test_langgraph_triage_to_investigation_workflow() -> None:
    manager = IncidentManager()
    record = manager.create_from_sample("disk_space_exhaustion")

    final_state = run_investigation_for_incident(
        incident=record.incident_input,
        incident_manager=manager,
    )

    assert final_state.current_stage == "investigated"
    assert final_state.triage is not None
    assert final_state.investigation is not None
    assert len(final_state.execution_history) == 2
    assert [step.agent_name for step in final_state.execution_history] == [
        "Triage Agent",
        "Investigation Agent",
    ]
    assert any("97.4%" in f for f in final_state.investigation.confirmed_findings)

    updated = manager.get_incident(record.incident_id)
    assert updated is not None
    assert updated.status == IncidentStatus.INVESTIGATING
