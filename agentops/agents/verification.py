"""Agent 5: Verification Agent — rechecks health, compares metrics, handles retries & reports."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from agentops.config import get_logger
from agentops.monitoring.detector import AnomalyDetector
from agentops.monitoring.service import MonitoringService
from agentops.schemas.monitoring import MonitoringSnapshot, SimulatedScenario
from agentops.schemas.state import (
    AgentOpsState,
    IncidentReport,
    MetricComparison,
    VerificationResult,
    WorkflowStepLog,
)

logger = get_logger(__name__)


def _compare_snapshots(
    before: Optional[MonitoringSnapshot],
    after: Optional[MonitoringSnapshot],
) -> List[MetricComparison]:
    if before is None or after is None:
        return []

    bm = before.system_metrics
    am = after.system_metrics
    comparisons = [
        MetricComparison(
            metric_name="CPU Utilization",
            before_value=f"{bm.cpu_percent:.1f}%",
            after_value=f"{am.cpu_percent:.1f}%",
            delta=f"{am.cpu_percent - bm.cpu_percent:+.1f}%",
            improved=am.cpu_percent <= bm.cpu_percent,
        ),
        MetricComparison(
            metric_name="RAM Utilization",
            before_value=f"{bm.ram_percent:.1f}%",
            after_value=f"{am.ram_percent:.1f}%",
            delta=f"{am.ram_percent - bm.ram_percent:+.1f}%",
            improved=am.ram_percent <= bm.ram_percent,
        ),
        MetricComparison(
            metric_name="Disk Utilization",
            before_value=f"{bm.disk_percent:.1f}%",
            after_value=f"{am.disk_percent:.1f}%",
            delta=f"{am.disk_percent - bm.disk_percent:+.1f}%",
            improved=am.disk_percent <= bm.disk_percent,
        ),
    ]

    if before.http_health is not None and after.http_health is not None:
        bh = before.http_health
        ah = after.http_health
        comparisons.append(
            MetricComparison(
                metric_name="HTTP Status",
                before_value=str(bh.status_code or "Unreachable"),
                after_value=str(ah.status_code or "Unreachable"),
                delta="Restored" if ah.is_healthy and not bh.is_healthy else "Unchanged",
                improved=ah.is_healthy and (not bh.is_healthy or ah.is_healthy),
            )
        )
        if bh.response_time_ms is not None and ah.response_time_ms is not None:
            comparisons.append(
                MetricComparison(
                    metric_name="HTTP Latency",
                    before_value=f"{bh.response_time_ms:.1f} ms",
                    after_value=f"{ah.response_time_ms:.1f} ms",
                    delta=f"{ah.response_time_ms - bh.response_time_ms:+.1f} ms",
                    improved=ah.response_time_ms <= bh.response_time_ms,
                )
            )
    return comparisons


class VerificationAgent:
    """Rechecks server health, compares before/after metrics, and decides resolution vs retry."""

    def __init__(self, monitoring_service: Optional[MonitoringService] = None) -> None:
        self.monitoring_service = monitoring_service or MonitoringService()
        self.detector = AnomalyDetector()

    def verify(self, state: AgentOpsState) -> VerificationResult:
        """Collect fresh post-recovery snapshot, compare metrics, and evaluate resolution."""
        before = state.incident.monitoring_snapshot
        target_url = (
            before.http_health.target_url
            if before is not None and before.http_health is not None
            else None
        )

        if state.incident.is_simulated:
            if state.simulated_post_check_healthy:
                scenario = SimulatedScenario.HEALTHY
            else:
                raw_scen = state.incident.metadata.get("scenario", SimulatedScenario.HTTP_500_LATENCY.value)
                try:
                    scenario = SimulatedScenario(raw_scen)
                except ValueError:
                    scenario = SimulatedScenario.HTTP_500_LATENCY
            after, after_event = self.monitoring_service.run_manual_check(
                target_url=target_url,
                simulated_scenario=scenario,
            )
        else:
            after, after_event = self.monitoring_service.run_manual_check(target_url=target_url)

        comparisons = _compare_snapshots(before, after)
        remaining = [a.message for a in after_event.anomalies] if after_event is not None else []
        is_resolved = after_event is None

        if is_resolved:
            status_label = "Resolved"
            summary = (
                f"Post-recovery verification passed ({'simulated' if after.is_simulated else 'live'} check): "
                "no anomalies remain."
            )
            escalated = False
            next_retry = state.retry_count
        else:
            if state.retry_count < state.max_retries:
                status_label = "Unresolved - Retry"
                next_retry = state.retry_count + 1
                escalated = False
                summary = (
                    f"Verification detected {len(remaining)} remaining anomaly(ies); "
                    f"routing back to Investigation (retry {next_retry}/{state.max_retries})."
                )
            else:
                status_label = "Escalated - Max Retries Reached"
                next_retry = state.retry_count
                escalated = True
                summary = (
                    f"Verification failed after {state.max_retries} retry(ies); "
                    "escalating incident to human on-call."
                )

        return VerificationResult(
            is_resolved=is_resolved,
            status_label=status_label,
            before_snapshot=before,
            after_snapshot=after,
            comparisons=comparisons,
            remaining_anomalies=remaining,
            verification_summary=summary,
            is_simulated=after.is_simulated,
            retry_count=next_retry,
            escalated=escalated,
        )


def verification_node(state: AgentOpsState) -> Dict[str, Any]:
    """LangGraph node for Agent 5: Verification Agent."""
    agent = VerificationAgent()
    result = agent.verify(state)

    if result.is_resolved:
        stage = "verified_resolved"
    elif result.escalated:
        stage = "escalated"
    else:
        stage = "retry_investigation"

    logger.info(
        "Verification completed for %s -> resolved=%s escalated=%s retry=%d",
        state.incident.incident_id,
        result.is_resolved,
        result.escalated,
        result.retry_count,
    )
    step = WorkflowStepLog(
        step_name="verification",
        agent_name="Verification Agent",
        status="completed",
        summary=result.verification_summary,
        analysis_mode="simulated_check" if result.is_simulated else "live_check",
        details=result.model_dump(mode="json"),
    )
    return {
        "verification": result,
        "is_resolved": result.is_resolved,
        "escalated": result.escalated,
        "retry_count": result.retry_count,
        "current_stage": stage,
        "execution_history": [step],
    }


def final_report_node(state: AgentOpsState) -> Dict[str, Any]:
    """Generate the final structured IncidentReport at the end of the workflow."""
    triage = state.triage
    inv = state.investigation
    kb = state.knowledge
    ver = state.verification

    if state.is_resolved:
        final_status = "Resolved"
    elif state.approval_status == "rejected":
        final_status = "Escalated (Approval Rejected)"
    else:
        final_status = "Escalated"

    triage_summary = (
        f"{triage.category} | {triage.severity.value} ({triage.priority})"
        if triage
        else "Not triaged"
    )
    root_cause_summary = (
        inv.root_cause_candidates[0]
        if inv and inv.root_cause_candidates
        else (inv.investigation_summary if inv else "No investigation recorded")
    )
    sources = kb.document_sources if kb else []
    actions = [
        f"{r.tool_name}: {r.status} — {r.output_message}"
        for r in state.execution_results
    ]
    ver_summary = (
        ver.verification_summary
        if ver
        else ("Recovery plan rejected by human operator." if state.approval_status == "rejected" else "Verification skipped.")
    )

    md_lines = [
        f"# Incident Report: {state.incident.title}",
        f"- **Incident ID**: `{state.incident.incident_id}`",
        f"- **Final Status**: {final_status}",
        f"- **Data Mode**: {'Simulated Demo' if state.incident.is_simulated else 'Real / Live'}",
        f"- **Triage**: {triage_summary}",
        f"- **Top Root Cause Candidate**: {root_cause_summary}",
        "",
        "## Knowledge Sources Cited",
        *(f"- {s}" for s in (sources or ["None"])),
        "",
        "## Recovery Actions",
        *(f"- {a}" for a in (actions or ["No recovery actions executed."])),
        "",
        "## Verification",
        ver_summary,
    ]
    if ver and ver.comparisons:
        md_lines.extend(["", "| Metric | Before | After | Delta |", "|---|---|---|---|"])
        for c in ver.comparisons:
            md_lines.append(f"| {c.metric_name} | {c.before_value} | {c.after_value} | {c.delta} |")

    report = IncidentReport(
        incident_id=state.incident.incident_id,
        title=state.incident.title,
        final_status=final_status,
        is_resolved=state.is_resolved,
        escalated=state.escalated or (state.approval_status == "rejected"),
        is_simulated=state.incident.is_simulated,
        triage_summary=triage_summary,
        root_cause_summary=root_cause_summary,
        knowledge_sources=sources,
        actions_taken=actions,
        verification_summary=ver_summary,
        markdown_report="\n".join(md_lines),
    )

    step = WorkflowStepLog(
        step_name="final_report",
        agent_name="Report Generator",
        status="completed",
        summary=f"Generated Incident Report {report.report_id} ({final_status}).",
        analysis_mode="deterministic",
    )
    return {
        "final_report": report,
        "current_stage": "completed",
        "execution_history": [step],
    }
