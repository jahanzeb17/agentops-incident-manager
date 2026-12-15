"""Agent 2: Investigation Agent — analyzes logs & metrics, separates facts from hypotheses."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from langchain_core.messages import HumanMessage, SystemMessage

from agentops.agents.llm import get_gemini_llm
from agentops.config import get_logger
from agentops.schemas.incident import IncidentInput
from agentops.schemas.state import (
    AgentOpsState,
    EvidenceItem,
    InvestigationResult,
    TriageResult,
    WorkflowStepLog,
)

logger = get_logger(__name__)

_INVESTIGATION_SYSTEM_PROMPT = """You are Agent 2 (Investigation Agent) in an autonomous IT Incident Management System (AgentOps).
Analyze the incident description, triage classification, server metrics (CPU, RAM, disk, network, HTTP health),
and server log summaries/lines.
CRITICAL RULE: Clearly separate 'confirmed_findings' (facts directly observed in the provided metrics or logs)
from 'hypotheses' (inferred root causes that have not yet been directly proven).
Provide abnormal_patterns, ranked root_cause_candidates, supporting_evidence items, and a concise investigation_summary."""


def _format_investigation_prompt(
    incident: IncidentInput,
    triage: Optional[TriageResult],
    retry_count: int,
    prior_verification: Optional[Any],
) -> str:
    lines = [
        f"Incident ID: {incident.incident_id}",
        f"Title: {incident.title}",
        f"Affected Service: {incident.affected_service or 'Not specified'}",
        f"Description: {incident.description}",
        f"Retry Attempt: {retry_count}",
    ]
    if triage is not None:
        lines.append(
            f"Triage: category={triage.category}, severity={triage.severity.value}, "
            f"priority={triage.priority}, focus={triage.recommended_focus}"
        )
    if incident.monitoring_snapshot is not None:
        snap = incident.monitoring_snapshot
        m = snap.system_metrics
        lines.append(
            f"Metrics (source={snap.data_source.value}, scope={snap.host_scope}): "
            f"CPU={m.cpu_percent:.1f}%, RAM={m.ram_percent:.1f}% ({m.ram_used_mb:.0f}/{m.ram_total_mb:.0f} MB), "
            f"Disk={m.disk_percent:.1f}% ({m.disk_used_gb:.1f}/{m.disk_total_gb:.1f} GB), "
            f"Net(sent={m.network.bytes_sent}, recv={m.network.bytes_recv}, errin={m.network.errin}, errout={m.network.errout})"
        )
        if snap.http_health is not None:
            h = snap.http_health
            lines.append(
                f"HTTP Health: url={h.target_url}, status={h.status_code}, "
                f"latency_ms={h.response_time_ms}, healthy={h.is_healthy}, error={h.error_message}"
            )
    if incident.log_summary is not None:
        ls = incident.log_summary
        lines.append(
            f"Log Summary ({ls.filename}): total={ls.total_lines}, critical={ls.critical_count}, "
            f"error={ls.error_count}, warning={ls.warning_count}, patterns={ls.detected_patterns}"
        )
        if ls.sample_error_lines:
            lines.append("Sample Error Lines:\n" + "\n".join(ls.sample_error_lines[:10]))
    if incident.raw_logs:
        lines.append("Raw Logs (excerpt):\n" + incident.raw_logs[:3000])
    if prior_verification is not None:
        lines.append(f"Prior Verification Feedback (why retry was triggered): {prior_verification}")
    return "\n".join(lines)


class InvestigationAgent:
    """Analyzes telemetry and logs to separate confirmed findings from root-cause hypotheses."""

    def __init__(self, llm: Optional[Any] = None, allow_env_llm: bool = True) -> None:
        if llm is not None:
            self.llm = llm
        elif allow_env_llm:
            self.llm = get_gemini_llm(temperature=0.1)
        else:
            self.llm = None

    def run(
        self,
        incident: IncidentInput,
        triage: Optional[TriageResult] = None,
        retry_count: int = 0,
        prior_verification: Optional[Any] = None,
    ) -> InvestigationResult:
        """Investigate the incident and return structured findings and hypotheses."""
        if self.llm is not None:
            try:
                structured_llm = self.llm.with_structured_output(InvestigationResult)
                messages = [
                    SystemMessage(content=_INVESTIGATION_SYSTEM_PROMPT),
                    HumanMessage(
                        content=_format_investigation_prompt(
                            incident=incident,
                            triage=triage,
                            retry_count=retry_count,
                            prior_verification=prior_verification,
                        )
                    ),
                ]
                result = structured_llm.invoke(messages)
                if isinstance(result, InvestigationResult):
                    return result.model_copy(update={"analysis_mode": "gemini_llm"})
            except Exception as exc:
                logger.warning(
                    "Gemini LLM investigation failed for %s (%s); using rule-based fallback.",
                    incident.incident_id,
                    exc,
                )

        return self._rule_based_investigation(
            incident=incident,
            triage=triage,
            retry_count=retry_count,
        )

    @staticmethod
    def _rule_based_investigation(
        incident: IncidentInput,
        triage: Optional[TriageResult] = None,
        retry_count: int = 0,
    ) -> InvestigationResult:
        """Deterministic evidence-grounded investigation separating facts from hypotheses."""
        abnormal_patterns: List[str] = []
        confirmed_findings: List[str] = []
        hypotheses: List[str] = []
        root_causes: List[str] = []
        evidence: List[EvidenceItem] = []

        snap = incident.monitoring_snapshot
        if snap is not None:
            m = snap.system_metrics
            src_label = "simulated metrics" if snap.is_simulated else "live host metrics"
            if m.cpu_percent >= 75.0:
                msg = f"CPU utilization observed at {m.cpu_percent:.1f}% ({src_label})."
                abnormal_patterns.append("Elevated CPU Utilization")
                confirmed_findings.append(msg)
                evidence.append(EvidenceItem(source="metrics", observation=msg, severity_hint="critical" if m.cpu_percent >= 90 else "warning"))
                hypotheses.append("Runaway worker process, tight loop, or thread pool contention may be saturating CPU cores.")
                root_causes.append("CPU saturation / runaway application thread")

            if m.ram_percent >= 80.0:
                msg = f"RAM utilization observed at {m.ram_percent:.1f}% ({m.ram_used_mb:.0f}/{m.ram_total_mb:.0f} MB, {src_label})."
                abnormal_patterns.append("High Memory / RAM Pressure")
                confirmed_findings.append(msg)
                evidence.append(EvidenceItem(source="metrics", observation=msg, severity_hint="critical" if m.ram_percent >= 92 else "warning"))
                hypotheses.append("In-memory cache growth or unclosed object references may be causing memory exhaustion / OOM kills.")
                root_causes.append("Memory leak or undersized worker heap limit")

            if m.disk_percent >= 80.0:
                msg = f"Disk utilization observed at {m.disk_percent:.1f}% ({m.disk_used_gb:.1f}/{m.disk_total_gb:.1f} GB, {src_label})."
                abnormal_patterns.append("Critical Disk Capacity")
                confirmed_findings.append(msg)
                evidence.append(EvidenceItem(source="metrics", observation=msg, severity_hint="critical" if m.disk_percent >= 95 else "warning"))
                hypotheses.append("Unrotated application logs or temporary upload files may have filled the storage volume.")
                root_causes.append("Disk volume exhaustion blocking writes")

            if m.network.errin > 0 or m.network.errout > 0:
                msg = f"Network interface errors detected (errin={m.network.errin}, errout={m.network.errout})."
                abnormal_patterns.append("Network Interface Errors")
                confirmed_findings.append(msg)
                evidence.append(EvidenceItem(source="metrics", observation=msg, severity_hint="warning"))

            if snap.http_health is not None:
                h = snap.http_health
                if not h.is_healthy or (h.response_time_ms is not None and h.response_time_ms >= 1000.0):
                    msg = (
                        f"HTTP endpoint {h.target_url} returned status={h.status_code} "
                        f"with {h.response_time_ms} ms latency (error={h.error_message})."
                    )
                    abnormal_patterns.append("HTTP Endpoint Degradation")
                    confirmed_findings.append(msg)
                    evidence.append(EvidenceItem(source="metrics", observation=msg, severity_hint="critical" if not h.is_healthy else "warning"))
                    if h.status_code is not None and h.status_code >= 500:
                        hypotheses.append("Upstream dependency failure, exhausted DB connection pool, or crashed worker may be causing HTTP 5xx responses.")
                        root_causes.append("Application/upstream failure returning HTTP 5xx")

        if incident.log_summary is not None:
            ls = incident.log_summary
            log_msg = (
                f"Log file '{ls.filename}' contains {ls.critical_count} CRITICAL, "
                f"{ls.error_count} ERROR, and {ls.warning_count} WARNING entries."
            )
            confirmed_findings.append(log_msg)
            evidence.append(EvidenceItem(source="logs", observation=log_msg, severity_hint="critical" if ls.critical_count > 0 else "warning"))

            for pat in ls.detected_patterns:
                if pat not in abnormal_patterns:
                    abnormal_patterns.append(pat)

            if ls.sample_error_lines:
                evidence.append(
                    EvidenceItem(
                        source="logs",
                        observation=f"Sample error line: {ls.sample_error_lines[0]}",
                        severity_hint="critical",
                    )
                )

            if "Database / Connection Failure" in ls.detected_patterns:
                hypotheses.append("Database connection pool exhaustion or downstream DB latency spike is blocking request completion.")
                root_causes.insert(0, "Database connection pool exhaustion")
            if "Memory / OOM Pressure" in ls.detected_patterns and "Memory leak or undersized worker heap limit" not in root_causes:
                hypotheses.append("OOM killer or MemoryError is terminating worker processes under load.")
                root_causes.insert(0, "Worker process OOM termination")
            if "Disk / Storage Full" in ls.detected_patterns and "Disk volume exhaustion blocking writes" not in root_causes:
                hypotheses.insert(0, "Storage partition exhaustion (ENOSPC) is preventing log/session writes.")
                root_causes.insert(0, "Storage volume full (ENOSPC)")

        # If neither metrics nor logs were provided (e.g. pure manual description)
        if not confirmed_findings:
            desc_obs = f"User-reported symptom: {incident.description}"
            confirmed_findings.append(desc_obs)
            evidence.append(EvidenceItem(source="description", observation=desc_obs, severity_hint="info"))
            hypotheses.append(
                f"Reported symptoms for '{incident.affected_service or 'target service'}' suggest application or dependency degradation; live metrics/logs are needed to confirm."
            )
            root_causes.append(f"Unverified degradation in {triage.category if triage else 'target service'}")

        if not hypotheses:
            hypotheses.append("Correlate recent deployments or traffic spikes with observed resource saturation.")

        if retry_count > 0:
            hypotheses.append(f"Re-investigating on retry #{retry_count} after prior resolution did not fully restore health.")

        summary = (
            f"Identified {len(confirmed_findings)} confirmed finding(s) and {len(hypotheses)} hypothesis(es). "
            f"Top root cause candidate: {root_causes[0] if root_causes else 'Requires further diagnostics'}."
        )

        return InvestigationResult(
            abnormal_patterns=abnormal_patterns,
            confirmed_findings=confirmed_findings,
            hypotheses=hypotheses,
            root_cause_candidates=root_causes,
            supporting_evidence=evidence,
            investigation_summary=summary,
            analysis_mode="rule_based_fallback",
        )


def investigation_node(state: AgentOpsState) -> Dict[str, Any]:
    """LangGraph node for Agent 2: Investigation Agent."""
    agent = InvestigationAgent()
    result = agent.run(
        incident=state.incident,
        triage=state.triage,
        retry_count=state.retry_count,
        prior_verification=state.verification,
    )
    logger.info(
        "Investigation completed for %s -> findings=%d hypotheses=%d mode=%s",
        state.incident.incident_id,
        len(result.confirmed_findings),
        len(result.hypotheses),
        result.analysis_mode,
    )
    step = WorkflowStepLog(
        step_name="investigation",
        agent_name="Investigation Agent",
        status="completed",
        summary=result.investigation_summary,
        analysis_mode=result.analysis_mode,
        details=result.model_dump(),
    )
    return {
        "investigation": result,
        "current_stage": "investigated",
        "execution_history": [step],
    }
