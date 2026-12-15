"""Agent 1: Triage Agent — categorizes incidents, assigns severity & priority."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from langchain_core.messages import HumanMessage, SystemMessage

from agentops.agents.llm import get_gemini_llm
from agentops.config import get_logger
from agentops.schemas.incident import IncidentInput
from agentops.schemas.monitoring import EventSeverity
from agentops.schemas.state import AgentOpsState, TriageResult, WorkflowStepLog

logger = get_logger(__name__)

_TRIAGE_SYSTEM_PROMPT = """You are Agent 1 (Triage Agent) in an autonomous IT Incident Management System (AgentOps).
Analyze the incoming incident payload (description, monitoring metrics if present, and log summary if present).
Classify the incident into a clear category (e.g., "Application / HTTP", "Memory / RAM", "Compute / CPU",
"Storage / Disk", "Database / Connectivity", or "General / Service Degradation"), assign severity
(Critical, High, Medium, or Low), assign operational priority (P1 - Immediate, P2 - High, P3 - Medium, or P4 - Low),
provide a concise evidence-based rationale, and list 2-4 recommended investigation focus areas."""

_SEVERITY_TO_PRIORITY = {
    EventSeverity.CRITICAL: "P1 - Immediate",
    EventSeverity.HIGH: "P2 - High",
    EventSeverity.MEDIUM: "P3 - Medium",
    EventSeverity.LOW: "P4 - Low",
}


def _format_incident_prompt(incident: IncidentInput) -> str:
    parts = [
        f"Incident ID: {incident.incident_id}",
        f"Input Type: {incident.input_type.value}",
        f"Title: {incident.title}",
        f"Affected Service: {incident.affected_service or 'Not specified'}",
        f"Description: {incident.description}",
        f"Simulated Data: {incident.is_simulated}",
    ]
    if incident.monitoring_snapshot is not None:
        m = incident.monitoring_snapshot.system_metrics
        parts.append(
            f"System Metrics: CPU={m.cpu_percent:.1f}%, RAM={m.ram_percent:.1f}%, Disk={m.disk_percent:.1f}%"
        )
        if incident.monitoring_snapshot.http_health is not None:
            h = incident.monitoring_snapshot.http_health
            parts.append(
                f"HTTP Health: url={h.target_url}, status={h.status_code}, "
                f"latency_ms={h.response_time_ms}, healthy={h.is_healthy}, error={h.error_message}"
            )
    if incident.log_summary is not None:
        ls = incident.log_summary
        parts.append(
            f"Log Summary ({ls.filename}): total={ls.total_lines}, critical={ls.critical_count}, "
            f"error={ls.error_count}, warning={ls.warning_count}, patterns={ls.detected_patterns}"
        )
    return "\n".join(parts)


class TriageAgent:
    """Categorizes incidents and assigns severity and priority."""

    def __init__(self, llm: Optional[Any] = None, allow_env_llm: bool = True) -> None:
        if llm is not None:
            self.llm = llm
        elif allow_env_llm:
            self.llm = get_gemini_llm(temperature=0.1)
        else:
            self.llm = None

    def run(self, incident: IncidentInput) -> TriageResult:
        """Analyze an IncidentInput and return a structured TriageResult."""
        if self.llm is not None:
            try:
                structured_llm = self.llm.with_structured_output(TriageResult)
                messages = [
                    SystemMessage(content=_TRIAGE_SYSTEM_PROMPT),
                    HumanMessage(content=_format_incident_prompt(incident)),
                ]
                result = structured_llm.invoke(messages)
                if isinstance(result, TriageResult):
                    return result.model_copy(update={"analysis_mode": "gemini_llm"})
            except Exception as exc:
                logger.warning(
                    "Gemini LLM triage failed for %s (%s); using rule-based fallback.",
                    incident.incident_id,
                    exc,
                )

        return self._rule_based_triage(incident)

    @staticmethod
    def _rule_based_triage(incident: IncidentInput) -> TriageResult:
        """Deterministic fallback triage using metrics, log patterns, and keywords."""
        text = f"{incident.title} {incident.description}".lower()
        patterns = set(incident.log_summary.detected_patterns) if incident.log_summary else set()
        snap = incident.monitoring_snapshot

        category = "General / Service Degradation"
        severity = EventSeverity.MEDIUM
        focus: List[str] = []
        reasons: List[str] = []

        # 1. Determine primary category (prioritize underlying resource exhaustion when present)
        if (snap and snap.system_metrics.disk_percent >= 80.0) or "Disk / Storage Full" in patterns or "disk" in text:
            category = "Storage / Disk"
            focus.append("Check disk usage, log rotation, and temporary file growth")
        elif (snap and snap.system_metrics.ram_percent >= 90.0) or "Memory / OOM Pressure" in patterns or any(k in text for k in ("oom", "memory", "ram")):
            category = "Memory / RAM"
            focus.append("Analyze memory allocation, OOM killer logs, and worker heap limits")
        elif (snap and snap.system_metrics.cpu_percent >= 90.0) or "CPU / Thread Saturation" in patterns or "cpu" in text:
            category = "Compute / CPU"
            focus.append("Profile high-CPU processes and thread pool saturation")
        elif snap and snap.http_health and not snap.http_health.is_healthy:
            category = "Application / HTTP"
            focus.append("Inspect HTTP endpoint logs and upstream dependency latency")
        elif "HTTP 5xx Server Error" in patterns or any(k in text for k in ("500", "502", "503", "http")):
            category = "Application / HTTP"
            focus.append("Review application error logs and HTTP status codes")
        elif "Database / Connection Failure" in patterns or any(k in text for k in ("database", "db", "pool", "connection")):
            category = "Database / Connectivity"
            focus.append("Inspect database connection pool utilization and timeouts")

        # 2. Determine severity
        is_critical = False
        is_high = False

        if snap is not None:
            m = snap.system_metrics
            h = snap.http_health
            if m.cpu_percent >= 90.0 or m.ram_percent >= 92.0 or m.disk_percent >= 95.0:
                is_critical = True
                reasons.append(f"Host resource critical (CPU={m.cpu_percent:.1f}%, RAM={m.ram_percent:.1f}%, Disk={m.disk_percent:.1f}%).")
            elif m.cpu_percent >= 75.0 or m.ram_percent >= 80.0 or m.disk_percent >= 80.0:
                is_high = True
                reasons.append(f"Host resource elevated (CPU={m.cpu_percent:.1f}%, RAM={m.ram_percent:.1f}%, Disk={m.disk_percent:.1f}%).")

            if h is not None:
                if h.status_code is None or h.status_code >= 500 or (h.response_time_ms is not None and h.response_time_ms >= 3000.0):
                    is_critical = True
                    reasons.append(f"HTTP health critical (status={h.status_code}, latency={h.response_time_ms}ms).")
                elif not h.is_healthy or (h.response_time_ms is not None and h.response_time_ms >= 1000.0):
                    is_high = True
                    reasons.append(f"HTTP health degraded (status={h.status_code}, latency={h.response_time_ms}ms).")

        if incident.log_summary is not None:
            ls = incident.log_summary
            if ls.critical_count > 0:
                is_critical = True
                reasons.append(f"Logs contain {ls.critical_count} CRITICAL entries.")
            elif ls.error_count > 0:
                is_high = True
                reasons.append(f"Logs contain {ls.error_count} ERROR entries.")

        if any(k in text for k in ("critical", "outage", "down", "500", "503", "oom", "no space")):
            is_critical = True
            reasons.append("Incident description indicates service outage or critical failure.")
        elif any(k in text for k in ("error", "timeout", "slow", "high", "degraded")):
            is_high = True
            reasons.append("Incident description indicates active error or performance degradation.")
        elif any(k in text for k in ("minor", "cosmetic", "low", "informational")):
            severity = EventSeverity.LOW
            reasons.append("Incident description indicates minor or low-impact issue.")

        if is_critical:
            severity = EventSeverity.CRITICAL
        elif is_high:
            severity = EventSeverity.HIGH

        if not focus:
            focus.append("Correlate recent logs with current server metrics")
        if incident.log_summary is not None:
            focus.append(f"Inspect {incident.log_summary.filename} error lines")

        rationale = " ".join(reasons) if reasons else "Classified from incident description."
        return TriageResult(
            category=category,
            severity=severity,
            priority=_SEVERITY_TO_PRIORITY[severity],
            rationale=rationale,
            recommended_focus=focus,
            analysis_mode="rule_based_fallback",
        )


def triage_node(state: AgentOpsState) -> Dict[str, Any]:
    """LangGraph node for Agent 1: Triage Agent."""
    agent = TriageAgent()
    result = agent.run(state.incident)
    logger.info(
        "Triage completed for %s -> category=%s severity=%s priority=%s mode=%s",
        state.incident.incident_id,
        result.category,
        result.severity.value,
        result.priority,
        result.analysis_mode,
    )
    step = WorkflowStepLog(
        step_name="triage",
        agent_name="Triage Agent",
        status="completed",
        summary=f"Classified as '{result.category}' | Severity: {result.severity.value} ({result.priority})",
        analysis_mode=result.analysis_mode,
        details=result.model_dump(),
    )
    return {
        "triage": result,
        "current_stage": "triaged",
        "execution_history": [step],
    }
