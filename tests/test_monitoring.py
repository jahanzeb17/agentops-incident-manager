"""Unit and integration tests for Module 1: Server Monitoring and Data Collection."""

from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from pydantic import ValidationError

from agentops.monitoring import AnomalyDetector, MetricsCollector, MonitoringService
from agentops.schemas.monitoring import (
    DataSourceType,
    EventSeverity,
    HttpHealthResult,
    MonitoringSnapshot,
    MonitoringThresholds,
    NetworkStats,
    SimulatedScenario,
    SystemMetrics,
)


class _StatusHandler(BaseHTTPRequestHandler):
    status_to_return = 200

    def do_GET(self) -> None:  # noqa: N802
        self.send_response(self.status_to_return)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture()
def local_http_server():
    """Spin up an ephemeral local HTTP server for real requests health-check tests."""
    server = HTTPServer(("127.0.0.1", 0), _StatusHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server, f"http://127.0.0.1:{port}/health"
    server.shutdown()
    server.server_close()


def test_thresholds_validation_rejects_invalid_ordering() -> None:
    with pytest.raises(ValidationError):
        MonitoringThresholds(cpu_warning=90.0, cpu_critical=85.0)
    with pytest.raises(ValidationError):
        MonitoringThresholds(response_time_warning_ms=2000.0, response_time_critical_ms=1000.0)


def test_snapshot_source_consistency_validator() -> None:
    sys_metrics = SystemMetrics(
        cpu_percent=10.0,
        ram_percent=20.0,
        ram_used_mb=1000.0,
        ram_total_mb=5000.0,
        disk_percent=30.0,
        disk_used_gb=30.0,
        disk_total_gb=100.0,
        network=NetworkStats(bytes_sent=1, bytes_recv=1, packets_sent=1, packets_recv=1),
    )
    with pytest.raises(ValidationError):
        MonitoringSnapshot(
            data_source=DataSourceType.REAL,
            is_simulated=True,
            system_metrics=sys_metrics,
        )


def test_real_psutil_collection() -> None:
    collector = MetricsCollector(cpu_sample_interval=0.05)
    snapshot = collector.collect_real_snapshot(target_url=None)

    assert snapshot.data_source == DataSourceType.REAL
    assert snapshot.is_simulated is False
    assert snapshot.host_scope == "local_host"
    assert 0.0 <= snapshot.system_metrics.cpu_percent <= 100.0
    assert 0.0 <= snapshot.system_metrics.ram_percent <= 100.0
    assert snapshot.system_metrics.ram_total_mb > 0.0
    assert 0.0 <= snapshot.system_metrics.disk_percent <= 100.0
    assert snapshot.system_metrics.disk_total_gb > 0.0
    assert snapshot.http_health is None


def test_real_http_health_check_200_and_500(local_http_server) -> None:
    _, url = local_http_server
    collector = MetricsCollector(cpu_sample_interval=0.05)

    _StatusHandler.status_to_return = 200
    ok_res = collector.check_http_health(url)
    assert ok_res.status_code == 200
    assert ok_res.is_healthy is True
    assert ok_res.response_time_ms is not None and ok_res.response_time_ms >= 0.0
    assert ok_res.data_source == DataSourceType.REAL

    _StatusHandler.status_to_return = 500
    err_res = collector.check_http_health(url)
    assert err_res.status_code == 500
    assert err_res.is_healthy is False
    assert err_res.error_message == "HTTP 500"


def test_real_http_health_check_connection_error() -> None:
    collector = MetricsCollector(http_timeout_seconds=0.5)
    # Port 9 is discard / closed on localhost; ensures RequestException path is handled cleanly
    res = collector.check_http_health("http://127.0.0.1:59999/unreachable")
    assert res.status_code is None
    assert res.is_healthy is False
    assert res.error_message is not None


def test_simulated_scenarios_are_explicitly_labeled() -> None:
    collector = MetricsCollector()
    for scenario in SimulatedScenario:
        snap = collector.collect_simulated_snapshot(scenario=scenario)
        assert snap.data_source == DataSourceType.SIMULATED
        assert snap.is_simulated is True
        assert snap.host_scope == "simulated_demo"


def test_anomaly_detector_healthy_vs_critical() -> None:
    collector = MetricsCollector()
    detector = AnomalyDetector(MonitoringThresholds())

    healthy_snap = collector.collect_simulated_snapshot(SimulatedScenario.HEALTHY)
    assert detector.evaluate(healthy_snap) is None

    http_500_snap = collector.collect_simulated_snapshot(SimulatedScenario.HTTP_500_LATENCY)
    event = detector.evaluate(http_500_snap)
    assert event is not None
    assert event.severity == EventSeverity.CRITICAL
    assert event.is_simulated is True
    assert event.data_source == DataSourceType.SIMULATED
    metric_names = {a.metric_name for a in event.anomalies}
    assert "http_status_code" in metric_names
    assert "response_time_ms" in metric_names


def test_monitoring_service_manual_and_periodic() -> None:
    service = MonitoringService(collector=MetricsCollector(cpu_sample_interval=0.05), max_history=10)

    snap, event = service.run_manual_check(simulated_scenario=SimulatedScenario.HIGH_CPU)
    assert snap.is_simulated is True
    assert event is not None
    assert event.severity == EventSeverity.CRITICAL
    assert len(service.get_recent_snapshots()) == 1
    assert len(service.get_recent_events()) == 1

    # Update thresholds and test periodic polling
    service.update_thresholds(MonitoringThresholds(cpu_warning=50.0, cpu_critical=80.0))
    started = service.start_periodic_monitoring(
        interval_seconds=0.15,
        simulated_scenario=SimulatedScenario.HEALTHY,
    )
    assert started is True
    assert service.is_monitoring_active() is True
    time.sleep(0.35)
    service.stop_periodic_monitoring()
    assert service.is_monitoring_active() is False
    assert len(service.get_recent_snapshots()) >= 2
