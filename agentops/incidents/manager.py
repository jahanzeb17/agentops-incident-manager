"""IncidentManager handling ingestion from monitoring events, manual input, logs, and samples."""

from __future__ import annotations

import threading
from typing import Dict, List, Optional, Union

from agentops.config import get_logger
from agentops.incidents.log_parser import LogParser
from agentops.incidents.samples import get_sample_spec
from agentops.monitoring.collector import MetricsCollector
from agentops.schemas.incident import (
    IncidentInput,
    IncidentInputType,
    IncidentRecord,
    IncidentStatus,
    utc_now,
)
from agentops.schemas.monitoring import EventSeverity, MonitoringEvent

logger = get_logger(__name__)


class IncidentManager:
    """Thread-safe in-memory incident registry for AgentOps."""

    def __init__(self) -> None:
        self._records: Dict[str, IncidentRecord] = {}
        self._order: List[str] = []
        self._lock = threading.Lock()

    def _register(
        self,
        incident_input: IncidentInput,
        initial_severity: Optional[EventSeverity] = None,
    ) -> IncidentRecord:
        record = IncidentRecord(
            incident_id=incident_input.incident_id,
            status=IncidentStatus.OPEN,
            incident_input=incident_input,
            severity=initial_severity,
        )
        with self._lock:
            self._records[record.incident_id] = record
            self._order.append(record.incident_id)
        logger.info(
            "Registered incident %s [type=%s, simulated=%s]: %s",
            record.incident_id,
            incident_input.input_type.value,
            incident_input.is_simulated,
            incident_input.title,
        )
        return record

    def create_from_monitoring_event(self, event: MonitoringEvent) -> IncidentRecord:
        """Create an IncidentRecord from an automatically detected Module 1 MonitoringEvent."""
        affected = (
            event.snapshot.http_health.target_url
            if event.snapshot.http_health is not None
            else event.snapshot.host_scope
        )
        incident_input = IncidentInput(
            input_type=IncidentInputType.MONITORING_EVENT,
            title=event.title,
            description=event.summary,
            affected_service=affected,
            source_event_id=event.event_id,
            monitoring_snapshot=event.snapshot,
            is_simulated=event.is_simulated,
            metadata={
                "data_source": event.data_source.value,
                "anomaly_count": str(len(event.anomalies)),
            },
        )
        return self._register(incident_input, initial_severity=event.severity)

    def create_from_manual_input(
        self,
        title: str,
        description: str,
        affected_service: Optional[str] = None,
    ) -> IncidentRecord:
        """Create an IncidentRecord from a manually entered incident description."""
        clean_title = title.strip()
        clean_desc = description.strip()
        incident_input = IncidentInput(
            input_type=IncidentInputType.MANUAL,
            title=clean_title,
            description=clean_desc,
            affected_service=affected_service.strip() if affected_service else None,
            is_simulated=False,
        )
        return self._register(incident_input)

    def create_from_log_upload(
        self,
        filename: str,
        content: Union[str, bytes],
        title: Optional[str] = None,
        description: Optional[str] = None,
        affected_service: Optional[str] = None,
    ) -> IncidentRecord:
        """Validate, parse, and register an incident from uploaded .log or .txt server logs."""
        summary, _, raw_text = LogParser.parse(filename=filename, content=content)

        auto_title = title.strip() if title and title.strip() else f"Log Analysis: {summary.filename}"
        if description and description.strip():
            auto_desc = description.strip()
        else:
            patterns = ", ".join(summary.detected_patterns) if summary.detected_patterns else "No known error signature"
            auto_desc = (
                f"Uploaded server log '{summary.filename}' ({summary.total_lines} lines): "
                f"{summary.critical_count} critical, {summary.error_count} error, "
                f"{summary.warning_count} warning entries. Detected patterns: {patterns}."
            )

        incident_input = IncidentInput(
            input_type=IncidentInputType.LOG_UPLOAD,
            title=auto_title,
            description=auto_desc,
            affected_service=affected_service.strip() if affected_service else None,
            log_summary=summary,
            raw_logs=raw_text,
            is_simulated=False,
            metadata={"filename": summary.filename},
        )
        return self._register(incident_input)

    def create_from_sample(
        self,
        sample_id: str,
        collector: Optional[MetricsCollector] = None,
    ) -> IncidentRecord:
        """Create an explicitly labeled simulated incident from a built-in sample."""
        spec = get_sample_spec(sample_id)
        active_collector = collector or MetricsCollector()
        snapshot = active_collector.collect_simulated_snapshot(scenario=spec.scenario)
        log_summary, _, raw_text = LogParser.parse(
            filename=spec.log_filename,
            content=spec.sample_logs,
        )
        incident_input = IncidentInput(
            input_type=IncidentInputType.SAMPLE,
            title=f"[SIMULATED] {spec.title}",
            description=spec.description,
            affected_service=spec.affected_service,
            monitoring_snapshot=snapshot,
            log_summary=log_summary,
            raw_logs=raw_text,
            is_simulated=True,
            metadata={"sample_id": spec.sample_id, "scenario": spec.scenario.value},
        )
        return self._register(incident_input)

    def get_incident(self, incident_id: str) -> Optional[IncidentRecord]:
        with self._lock:
            return self._records.get(incident_id)

    def list_incidents(
        self,
        status: Optional[IncidentStatus] = None,
        limit: int = 100,
    ) -> List[IncidentRecord]:
        with self._lock:
            records = [self._records[iid] for iid in reversed(self._order)]
        if status is not None:
            records = [r for r in records if r.status == status]
        return records[:limit] if limit > 0 else []

    def update_status(
        self,
        incident_id: str,
        status: IncidentStatus,
        severity: Optional[EventSeverity] = None,
        category: Optional[str] = None,
        priority: Optional[str] = None,
        resolution_summary: Optional[str] = None,
    ) -> IncidentRecord:
        with self._lock:
            if incident_id not in self._records:
                raise KeyError(f"Incident '{incident_id}' not found.")
            rec = self._records[incident_id]
            updated = rec.model_copy(
                update={
                    "status": status,
                    "updated_at": utc_now(),
                    "severity": severity if severity is not None else rec.severity,
                    "category": category if category is not None else rec.category,
                    "priority": priority if priority is not None else rec.priority,
                    "resolution_summary": (
                        resolution_summary if resolution_summary is not None else rec.resolution_summary
                    ),
                }
            )
            self._records[incident_id] = updated
            return updated

    def get_statistics(self) -> Dict[str, int]:
        """Return aggregate incident counts by status for dashboard display."""
        with self._lock:
            records = list(self._records.values())
        stats = {
            "total": len(records),
            "open": sum(1 for r in records if r.status == IncidentStatus.OPEN),
            "investigating": sum(1 for r in records if r.status == IncidentStatus.INVESTIGATING),
            "awaiting_approval": sum(1 for r in records if r.status == IncidentStatus.AWAITING_APPROVAL),
            "resolved": sum(1 for r in records if r.status == IncidentStatus.RESOLVED),
            "escalated": sum(1 for r in records if r.status == IncidentStatus.ESCALATED),
        }
        return stats
