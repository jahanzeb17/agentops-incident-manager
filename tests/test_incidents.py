"""Unit and integration tests for Module 2: Incident Management and Input Processing."""

from __future__ import annotations

import pytest

from agentops.incidents import IncidentManager, LogParser, SAMPLE_INCIDENTS
from agentops.monitoring import MetricsCollector, MonitoringService
from agentops.schemas.incident import IncidentInputType, IncidentStatus, LogLevel
from agentops.schemas.monitoring import EventSeverity, SimulatedScenario


def test_log_parser_valid_log_and_txt() -> None:
    raw = (
        "2026-12-15T12:00:00Z INFO  api Starting request\n"
        "2026-12-15T12:00:05Z WARN  api Slow query latency 2100ms\n"
        "2026-12-15T12:00:08Z ERROR api Connection pool exhausted\n"
        "2026-12-15T12:00:09Z CRITICAL api HTTP 500 Internal Server Error\n"
    )
    summary, entries, decoded = LogParser.parse("server.log", raw.encode("utf-8"))
    assert summary.filename == "server.log"
    assert summary.total_lines == 4
    assert summary.critical_count == 1
    assert summary.error_count == 1
    assert summary.warning_count == 1
    assert "HTTP 5xx Server Error" in summary.detected_patterns
    assert "Database / Connection Failure" in summary.detected_patterns
    assert "High Latency / Timeout" in summary.detected_patterns
    assert entries[0].level == LogLevel.INFO
    assert entries[3].level == LogLevel.CRITICAL
    assert "HTTP 500" in decoded

    # Also verify .txt works
    txt_summary, _, _ = LogParser.parse("app_errors.txt", raw)
    assert txt_summary.total_lines == 4


def test_log_parser_rejects_invalid_extension_and_empty() -> None:
    with pytest.raises(ValueError, match="Unsupported log file extension"):
        LogParser.parse("malware.exe", "some content")

    with pytest.raises(ValueError, match="empty"):
        LogParser.parse("empty.log", "   \n  ")


def test_create_incident_from_monitoring_event_integration() -> None:
    service = MonitoringService(collector=MetricsCollector(cpu_sample_interval=0.05))
    _, event = service.run_manual_check(simulated_scenario=SimulatedScenario.HTTP_500_LATENCY)
    assert event is not None

    manager = IncidentManager()
    record = manager.create_from_monitoring_event(event)
    assert record.status == IncidentStatus.OPEN
    assert record.severity == EventSeverity.CRITICAL
    assert record.incident_input.input_type == IncidentInputType.MONITORING_EVENT
    assert record.incident_input.source_event_id == event.event_id
    assert record.incident_input.monitoring_snapshot is not None
    assert record.incident_input.is_simulated is True


def test_create_incident_from_manual_input() -> None:
    manager = IncidentManager()
    record = manager.create_from_manual_input(
        title="Checkout API returning 500",
        description="Application server returning HTTP 500 errors. Response time has increased significantly.",
        affected_service="checkout-service",
    )
    assert record.incident_input.input_type == IncidentInputType.MANUAL
    assert record.incident_input.is_simulated is False
    assert record.incident_input.affected_service == "checkout-service"
    assert manager.get_incident(record.incident_id) is not None


def test_create_incident_from_log_upload() -> None:
    manager = IncidentManager()
    log_bytes = (
        b"2026-12-15T12:10:00Z ERROR worker MemoryError: cannot allocate memory\n"
        b"2026-12-15T12:10:01Z CRITICAL worker Process exited with OOM\n"
    )
    record = manager.create_from_log_upload(
        filename="worker_crash.log",
        content=log_bytes,
        affected_service="worker-node",
    )
    assert record.incident_input.input_type == IncidentInputType.LOG_UPLOAD
    assert record.incident_input.log_summary is not None
    assert record.incident_input.log_summary.critical_count == 1
    assert "Memory / OOM Pressure" in record.incident_input.log_summary.detected_patterns


def test_create_incident_from_samples_and_lifecycle() -> None:
    manager = IncidentManager()
    for sample_id in SAMPLE_INCIDENTS:
        rec = manager.create_from_sample(sample_id)
        assert rec.incident_input.input_type == IncidentInputType.SAMPLE
        assert rec.incident_input.is_simulated is True
        assert rec.incident_input.monitoring_snapshot is not None
        assert rec.incident_input.log_summary is not None

    all_records = manager.list_incidents()
    assert len(all_records) == len(SAMPLE_INCIDENTS)

    first_id = all_records[0].incident_id
    updated = manager.update_status(
        first_id,
        status=IncidentStatus.RESOLVED,
        severity=EventSeverity.HIGH,
        category="Application / HTTP",
        priority="P1",
        resolution_summary="Restarted pool.",
    )
    assert updated.status == IncidentStatus.RESOLVED
    assert updated.priority == "P1"

    stats = manager.get_statistics()
    assert stats["total"] == len(SAMPLE_INCIDENTS)
    assert stats["resolved"] == 1
    assert stats["open"] == len(SAMPLE_INCIDENTS) - 1
