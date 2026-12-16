"""Shared LangGraph Pydantic state schema and agent output models."""

from __future__ import annotations

import operator
from datetime import datetime, timezone
from typing import Annotated, Any, Dict, List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator

from agentops.schemas.incident import IncidentInput
from agentops.schemas.monitoring import EventSeverity, MonitoringSnapshot


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class TriageResult(BaseModel):
    """Structured output produced by Agent 1: Triage Agent."""

    category: str = Field(description="Primary incident category, e.g., Application / HTTP, Compute / CPU.")
    severity: EventSeverity = Field(description="Assigned severity: Critical, High, Medium, or Low.")
    priority: str = Field(description="Operational priority, e.g., P1 - Immediate, P2 - High, P3 - Medium, P4 - Low.")
    rationale: str = Field(description="Concise justification based on incident metrics, logs, and description.")
    recommended_focus: List[str] = Field(
        default_factory=list,
        description="Key areas the Investigation Agent should inspect first.",
    )
    analysis_mode: str = Field(
        default="gemini_llm",
        description="Indicates whether triage used 'gemini_llm' or 'rule_based_fallback'.",
    )


class EvidenceItem(BaseModel):
    """Supporting evidence item linked to a specific telemetry or log source."""

    source: str = Field(description="Origin of evidence: 'metrics', 'logs', or 'description'.")
    observation: str = Field(description="Exact observed fact or metric reading.")
    severity_hint: str = Field(default="info", description="Indicator such as critical, warning, or info.")


class InvestigationResult(BaseModel):
    """Structured output produced by Agent 2: Investigation Agent."""

    abnormal_patterns: List[str] = Field(
        default_factory=list,
        description="Abnormal metric or log patterns detected during investigation.",
    )
    confirmed_findings: List[str] = Field(
        default_factory=list,
        description="Directly observed, verified facts from metrics and logs.",
    )
    hypotheses: List[str] = Field(
        default_factory=list,
        description="Plausible root-cause hypotheses that require further verification or action.",
    )
    root_cause_candidates: List[str] = Field(
        default_factory=list,
        description="Ranked list of potential root causes.",
    )
    supporting_evidence: List[EvidenceItem] = Field(
        default_factory=list,
        description="Structured evidence items backing the investigation.",
    )
    investigation_summary: str = Field(
        description="Concise synthesis of confirmed findings, hypotheses, and next diagnostic steps."
    )
    analysis_mode: str = Field(
        default="gemini_llm",
        description="Indicates whether investigation used 'gemini_llm' or 'rule_based_fallback'.",
    )


class RetrievedDocument(BaseModel):
    """Single troubleshooting document chunk retrieved from ChromaDB."""

    source: str = Field(description="Filename or runbook identifier.")
    title: str = Field(description="Human-readable document title.")
    doc_type: str = Field(description="Document format: pdf, txt, or md.")
    excerpt: str = Field(description="Relevant retrieved text chunk.")
    relevance_score: float = Field(ge=0.0, le=1.0, description="Normalized similarity score (0 to 1).")


class KnowledgeResult(BaseModel):
    """Structured output produced by Agent 3: Knowledge Agent (RAG)."""

    query_used: str = Field(description="Search query executed against ChromaDB.")
    retrieved_documents: List[RetrievedDocument] = Field(default_factory=list)
    recommended_procedures: List[str] = Field(
        default_factory=list,
        description="Evidence-based troubleshooting steps grounded in retrieved documents.",
    )
    document_sources: List[str] = Field(
        default_factory=list,
        description="Unique list of cited document sources.",
    )
    knowledge_summary: str = Field(
        description="Summary of retrieved troubleshooting guidance."
    )
    analysis_mode: str = Field(
        default="gemini_llm",
        description="Indicates whether synthesis used 'gemini_llm' or 'rag_retrieval_only'.",
    )


class ProposedAction(BaseModel):
    """Single safe simulated recovery action proposed by Agent 4."""

    action_id: str
    tool_name: str
    tool_args: Dict[str, Any] = Field(default_factory=dict)
    description: str
    rationale: str
    risk_level: str = Field(default="Low", description="Low, Medium, or High")
    is_simulated: bool = True


class ResolutionPlan(BaseModel):
    """Structured recovery plan produced by Agent 4: Resolution Agent."""

    plan_summary: str
    proposed_actions: List[ProposedAction] = Field(min_length=1)
    expected_impact: str
    rollback_notes: str
    analysis_mode: str = Field(
        default="gemini_llm",
        description="Indicates whether planning used 'gemini_llm' or 'rule_based_fallback'.",
    )


class ToolExecutionResult(BaseModel):
    """Result of executing (or skipping) a proposed recovery tool."""

    action_id: str
    tool_name: str
    status: str = Field(description="executed_simulated, skipped, or failed")
    is_simulated: bool = True
    output_message: str
    executed_at: datetime = Field(default_factory=utc_now)


class MetricComparison(BaseModel):
    """Before-and-after comparison for a single server or HTTP metric."""

    metric_name: str
    before_value: str
    after_value: str
    delta: str
    improved: bool


class VerificationResult(BaseModel):
    """Structured output produced by Agent 5: Verification Agent."""

    is_resolved: bool
    status_label: str
    before_snapshot: Optional[MonitoringSnapshot] = None
    after_snapshot: Optional[MonitoringSnapshot] = None
    comparisons: List[MetricComparison] = Field(default_factory=list)
    remaining_anomalies: List[str] = Field(default_factory=list)
    verification_summary: str
    is_simulated: bool = False
    retry_count: int = 0
    escalated: bool = False


class IncidentReport(BaseModel):
    """Final structured incident report generated at the end of the workflow."""

    report_id: str = Field(default_factory=lambda: f"rep-{uuid4().hex[:10]}")
    generated_at: datetime = Field(default_factory=utc_now)
    incident_id: str
    title: str
    final_status: str
    is_resolved: bool
    escalated: bool
    is_simulated: bool
    triage_summary: str
    root_cause_summary: str
    knowledge_sources: List[str] = Field(default_factory=list)
    actions_taken: List[str] = Field(default_factory=list)
    verification_summary: str
    markdown_report: str


class WorkflowStepLog(BaseModel):
    """Audit entry recording an individual agent node execution in LangGraph."""

    step_name: str
    agent_name: str
    status: str = "completed"
    summary: str
    analysis_mode: str = "deterministic"
    timestamp: datetime = Field(default_factory=utc_now)
    details: Dict[str, Any] = Field(default_factory=dict)


class AgentOpsState(BaseModel):
    """Central shared Pydantic state orchestrated by LangGraph."""

    incident: IncidentInput

    @field_validator("incident", mode="before")
    @classmethod
    def _coerce_reloaded_incident(cls, value: Any) -> Any:
        if not isinstance(value, IncidentInput) and hasattr(value, "model_dump"):
            return value.model_dump()
        return value
    triage: Optional[TriageResult] = None
    investigation: Optional[InvestigationResult] = None
    knowledge: Optional[KnowledgeResult] = None
    resolution: Optional[ResolutionPlan] = None
    approval_status: Optional[str] = None
    approval_notes: Optional[str] = None
    execution_results: List[ToolExecutionResult] = Field(default_factory=list)
    verification: Optional[VerificationResult] = None
    final_report: Optional[IncidentReport] = None
    simulated_post_check_healthy: bool = True
    retry_count: int = Field(default=0, ge=0)
    max_retries: int = Field(default=2, ge=0)
    current_stage: str = "initialized"
    is_resolved: bool = False
    escalated: bool = False
    error: Optional[str] = None
    execution_history: Annotated[List[WorkflowStepLog], operator.add] = Field(default_factory=list)