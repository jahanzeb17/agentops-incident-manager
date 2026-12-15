"""Threshold-based anomaly detection and structured MonitoringEvent emission."""

from __future__ import annotations

from typing import List, Optional

from agentops.config import get_logger
from agentops.schemas.monitoring import (
    AnomalyFinding,
    EventSeverity,
    MonitoringEvent,
    MonitoringSnapshot,
    MonitoringThresholds,
)

logger = get_logger(__name__)

_SEVERITY_RANK = {
    EventSeverity.LOW: 1,
    EventSeverity.MEDIUM: 2,
    EventSeverity.HIGH: 3,
    EventSeverity.CRITICAL: 4,
}


class AnomalyDetector:
    """Evaluates a MonitoringSnapshot against configurable thresholds."""

    def __init__(self, thresholds: Optional[MonitoringThresholds] = None) -> None:
        self.thresholds = thresholds or MonitoringThresholds()

    def evaluate(self, snapshot: MonitoringSnapshot) -> Optional[MonitoringEvent]:
        """Inspect snapshot metrics and return a MonitoringEvent if anomalies exist."""
        findings: List[AnomalyFinding] = []
        m = snapshot.system_metrics
        t = self.thresholds

        # CPU utilization
        if m.cpu_percent >= t.cpu_critical:
            findings.append(
                AnomalyFinding(
                    metric_name="cpu_percent",
                    category="Compute / CPU",
                    severity=EventSeverity.CRITICAL,
                    observed_value=f"{m.cpu_percent:.1f}%",
                    threshold_value=f"{t.cpu_critical:.1f}%",
                    message=f"CPU utilization critical at {m.cpu_percent:.1f}% (threshold {t.cpu_critical:.1f}%).",
                )
            )
        elif m.cpu_percent >= t.cpu_warning:
            findings.append(
                AnomalyFinding(
                    metric_name="cpu_percent",
                    category="Compute / CPU",
                    severity=EventSeverity.HIGH,
                    observed_value=f"{m.cpu_percent:.1f}%",
                    threshold_value=f"{t.cpu_warning:.1f}%",
                    message=f"CPU utilization elevated at {m.cpu_percent:.1f}% (warning {t.cpu_warning:.1f}%).",
                )
            )

        # RAM utilization
        if m.ram_percent >= t.ram_critical:
            findings.append(
                AnomalyFinding(
                    metric_name="ram_percent",
                    category="Memory / RAM",
                    severity=EventSeverity.CRITICAL,
                    observed_value=f"{m.ram_percent:.1f}%",
                    threshold_value=f"{t.ram_critical:.1f}%",
                    message=f"RAM utilization critical at {m.ram_percent:.1f}% (threshold {t.ram_critical:.1f}%).",
                )
            )
        elif m.ram_percent >= t.ram_warning:
            findings.append(
                AnomalyFinding(
                    metric_name="ram_percent",
                    category="Memory / RAM",
                    severity=EventSeverity.HIGH,
                    observed_value=f"{m.ram_percent:.1f}%",
                    threshold_value=f"{t.ram_warning:.1f}%",
                    message=f"RAM utilization elevated at {m.ram_percent:.1f}% (warning {t.ram_warning:.1f}%).",
                )
            )

        # Disk utilization
        if m.disk_percent >= t.disk_critical:
            findings.append(
                AnomalyFinding(
                    metric_name="disk_percent",
                    category="Storage / Disk",
                    severity=EventSeverity.CRITICAL,
                    observed_value=f"{m.disk_percent:.1f}%",
                    threshold_value=f"{t.disk_critical:.1f}%",
                    message=f"Disk utilization critical at {m.disk_percent:.1f}% (threshold {t.disk_critical:.1f}%).",
                )
            )
        elif m.disk_percent >= t.disk_warning:
            findings.append(
                AnomalyFinding(
                    metric_name="disk_percent",
                    category="Storage / Disk",
                    severity=EventSeverity.MEDIUM,
                    observed_value=f"{m.disk_percent:.1f}%",
                    threshold_value=f"{t.disk_warning:.1f}%",
                    message=f"Disk utilization elevated at {m.disk_percent:.1f}% (warning {t.disk_warning:.1f}%).",
                )
            )

        # HTTP health & response time
        if snapshot.http_health is not None:
            http = snapshot.http_health
            if http.status_code is None:
                findings.append(
                    AnomalyFinding(
                        metric_name="http_status_code",
                        category="Application / HTTP",
                        severity=EventSeverity.CRITICAL,
                        observed_value="Unreachable",
                        threshold_value=f"HTTP {t.expected_http_statuses}",
                        message=f"HTTP endpoint {http.target_url} unreachable: {http.error_message or 'connection error'}.",
                    )
                )
            elif http.status_code not in t.expected_http_statuses:
                sev = EventSeverity.CRITICAL if http.status_code >= 500 else EventSeverity.HIGH
                findings.append(
                    AnomalyFinding(
                        metric_name="http_status_code",
                        category="Application / HTTP",
                        severity=sev,
                        observed_value=f"HTTP {http.status_code}",
                        threshold_value=f"HTTP {t.expected_http_statuses}",
                        message=f"Unexpected HTTP {http.status_code} from {http.target_url}.",
                    )
                )

            if http.response_time_ms is not None:
                if http.response_time_ms >= t.response_time_critical_ms:
                    findings.append(
                        AnomalyFinding(
                            metric_name="response_time_ms",
                            category="Application / Latency",
                            severity=EventSeverity.CRITICAL,
                            observed_value=f"{http.response_time_ms:.1f} ms",
                            threshold_value=f"{t.response_time_critical_ms:.1f} ms",
                            message=(
                                f"HTTP response time critical at {http.response_time_ms:.1f} ms "
                                f"(threshold {t.response_time_critical_ms:.1f} ms)."
                            ),
                        )
                    )
                elif http.response_time_ms >= t.response_time_warning_ms:
                    findings.append(
                        AnomalyFinding(
                            metric_name="response_time_ms",
                            category="Application / Latency",
                            severity=EventSeverity.MEDIUM,
                            observed_value=f"{http.response_time_ms:.1f} ms",
                            threshold_value=f"{t.response_time_warning_ms:.1f} ms",
                            message=(
                                f"HTTP response time elevated at {http.response_time_ms:.1f} ms "
                                f"(warning {t.response_time_warning_ms:.1f} ms)."
                            ),
                        )
                    )

        if not findings:
            return None

        highest_severity = max(findings, key=lambda f: _SEVERITY_RANK[f.severity]).severity
        source_tag = "[SIMULATED] " if snapshot.is_simulated else ""
        title = f"{source_tag}{highest_severity.value} Anomaly Detected ({len(findings)} finding{'s' if len(findings) > 1 else ''})"
        summary = " | ".join(f.message for f in findings)

        event = MonitoringEvent(
            snapshot_id=snapshot.snapshot_id,
            data_source=snapshot.data_source,
            is_simulated=snapshot.is_simulated,
            severity=highest_severity,
            title=title,
            summary=summary,
            anomalies=findings,
            snapshot=snapshot,
        )
        logger.warning("MonitoringEvent emitted [%s]: %s", event.severity.value, event.summary)
        return event
