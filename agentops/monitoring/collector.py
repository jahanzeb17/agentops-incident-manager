"""Real host/HTTP metrics collection and explicitly labeled simulated demo scenarios."""

from __future__ import annotations

import time
from typing import Optional

import psutil
import requests

from agentops.config import DEFAULT_DISK_PATH, DEFAULT_HTTP_TIMEOUT_SECONDS, get_logger
from agentops.schemas.monitoring import (
    DataSourceType,
    HttpHealthResult,
    MonitoringSnapshot,
    NetworkStats,
    SimulatedScenario,
    SystemMetrics,
)

logger = get_logger(__name__)


class MetricsCollector:
    """Collects local host metrics via psutil and HTTP health via requests."""

    def __init__(
        self,
        disk_path: str = DEFAULT_DISK_PATH,
        http_timeout_seconds: float = DEFAULT_HTTP_TIMEOUT_SECONDS,
        cpu_sample_interval: float = 0.1,
    ) -> None:
        self.disk_path = disk_path
        self.http_timeout_seconds = http_timeout_seconds
        self.cpu_sample_interval = cpu_sample_interval

    def collect_system_metrics(self) -> SystemMetrics:
        """Collect real CPU, RAM, disk, and network metrics from the local host."""
        cpu_pct = float(psutil.cpu_percent(interval=self.cpu_sample_interval))
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage(self.disk_path)
        net = psutil.net_io_counters()

        network_stats = NetworkStats(
            bytes_sent=int(net.bytes_sent) if net else 0,
            bytes_recv=int(net.bytes_recv) if net else 0,
            packets_sent=int(net.packets_sent) if net else 0,
            packets_recv=int(net.packets_recv) if net else 0,
            errin=int(net.errin) if net else 0,
            errout=int(net.errout) if net else 0,
        )

        metrics = SystemMetrics(
            cpu_percent=round(cpu_pct, 2),
            ram_percent=round(float(mem.percent), 2),
            ram_used_mb=round(mem.used / (1024 * 1024), 2),
            ram_total_mb=round(mem.total / (1024 * 1024), 2),
            disk_percent=round(float(disk.percent), 2),
            disk_used_gb=round(disk.used / (1024**3), 2),
            disk_total_gb=round(disk.total / (1024**3), 2),
            network=network_stats,
            data_source=DataSourceType.REAL,
        )
        logger.debug(
            "Collected real system metrics: CPU=%.1f%% RAM=%.1f%% Disk=%.1f%%",
            metrics.cpu_percent,
            metrics.ram_percent,
            metrics.disk_percent,
        )
        return metrics

    def check_http_health(
        self,
        target_url: str,
        timeout_seconds: Optional[float] = None,
    ) -> HttpHealthResult:
        """Perform a real HTTP GET health check and measure response latency."""
        timeout = timeout_seconds if timeout_seconds is not None else self.http_timeout_seconds
        start = time.perf_counter()
        try:
            response = requests.get(target_url, timeout=timeout)
            elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
            is_healthy = 200 <= response.status_code < 400
            result = HttpHealthResult(
                target_url=target_url,
                status_code=response.status_code,
                response_time_ms=elapsed_ms,
                is_healthy=is_healthy,
                error_message=None if is_healthy else f"HTTP {response.status_code}",
                data_source=DataSourceType.REAL,
            )
            logger.info(
                "HTTP health check %s -> status=%s latency=%.1fms healthy=%s",
                target_url,
                response.status_code,
                elapsed_ms,
                is_healthy,
            )
            return result
        except requests.RequestException as exc:
            elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
            logger.warning("HTTP health check failed for %s: %s", target_url, exc)
            return HttpHealthResult(
                target_url=target_url,
                status_code=None,
                response_time_ms=elapsed_ms,
                is_healthy=False,
                error_message=str(exc),
                data_source=DataSourceType.REAL,
            )

    def collect_real_snapshot(
        self,
        target_url: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
    ) -> MonitoringSnapshot:
        """Collect a real monitoring snapshot for the local host and optional HTTP URL."""
        sys_metrics = self.collect_system_metrics()
        http_result = (
            self.check_http_health(target_url, timeout_seconds=timeout_seconds)
            if target_url
            else None
        )
        return MonitoringSnapshot(
            data_source=DataSourceType.REAL,
            is_simulated=False,
            host_scope="local_host",
            system_metrics=sys_metrics,
            http_health=http_result,
        )

    def collect_simulated_snapshot(
        self,
        scenario: SimulatedScenario = SimulatedScenario.HTTP_500_LATENCY,
        target_url: str = "http://demo-app.local/health",
    ) -> MonitoringSnapshot:
        """Generate an explicitly labeled simulated demo snapshot for testing/demos."""
        base_net = NetworkStats(
            bytes_sent=12_500_000,
            bytes_recv=34_800_000,
            packets_sent=18_400,
            packets_recv=24_900,
            errin=0,
            errout=0,
        )

        if scenario == SimulatedScenario.HEALTHY:
            sys_metrics = SystemMetrics(
                cpu_percent=24.5,
                ram_percent=48.2,
                ram_used_mb=3948.5,
                ram_total_mb=8192.0,
                disk_percent=41.0,
                disk_used_gb=41.0,
                disk_total_gb=100.0,
                network=base_net,
                data_source=DataSourceType.SIMULATED,
            )
            http_result = HttpHealthResult(
                target_url=target_url,
                status_code=200,
                response_time_ms=112.4,
                is_healthy=True,
                data_source=DataSourceType.SIMULATED,
            )
        elif scenario == SimulatedScenario.HIGH_CPU:
            sys_metrics = SystemMetrics(
                cpu_percent=95.8,
                ram_percent=71.0,
                ram_used_mb=5816.3,
                ram_total_mb=8192.0,
                disk_percent=52.0,
                disk_used_gb=52.0,
                disk_total_gb=100.0,
                network=base_net,
                data_source=DataSourceType.SIMULATED,
            )
            http_result = HttpHealthResult(
                target_url=target_url,
                status_code=200,
                response_time_ms=1450.0,
                is_healthy=True,
                data_source=DataSourceType.SIMULATED,
            )
        elif scenario == SimulatedScenario.MEMORY_PRESSURE:
            sys_metrics = SystemMetrics(
                cpu_percent=68.0,
                ram_percent=94.6,
                ram_used_mb=7749.6,
                ram_total_mb=8192.0,
                disk_percent=55.0,
                disk_used_gb=55.0,
                disk_total_gb=100.0,
                network=base_net,
                data_source=DataSourceType.SIMULATED,
            )
            http_result = HttpHealthResult(
                target_url=target_url,
                status_code=503,
                response_time_ms=2800.0,
                is_healthy=False,
                error_message="HTTP 503 Service Unavailable (simulated OOM pressure)",
                data_source=DataSourceType.SIMULATED,
            )
        elif scenario == SimulatedScenario.DISK_CRITICAL:
            sys_metrics = SystemMetrics(
                cpu_percent=42.0,
                ram_percent=60.5,
                ram_used_mb=4956.2,
                ram_total_mb=8192.0,
                disk_percent=97.4,
                disk_used_gb=97.4,
                disk_total_gb=100.0,
                network=base_net,
                data_source=DataSourceType.SIMULATED,
            )
            http_result = HttpHealthResult(
                target_url=target_url,
                status_code=500,
                response_time_ms=920.0,
                is_healthy=False,
                error_message="HTTP 500 Internal Server Error (simulated disk full)",
                data_source=DataSourceType.SIMULATED,
            )
        else:  # SimulatedScenario.HTTP_500_LATENCY
            sys_metrics = SystemMetrics(
                cpu_percent=83.4,
                ram_percent=84.1,
                ram_used_mb=6889.5,
                ram_total_mb=8192.0,
                disk_percent=61.2,
                disk_used_gb=61.2,
                disk_total_gb=100.0,
                network=base_net,
                data_source=DataSourceType.SIMULATED,
            )
            http_result = HttpHealthResult(
                target_url=target_url,
                status_code=500,
                response_time_ms=3420.5,
                is_healthy=False,
                error_message="HTTP 500 Internal Server Error (simulated demo)",
                data_source=DataSourceType.SIMULATED,
            )

        logger.info("Generated simulated snapshot for scenario=%s", scenario.value)
        return MonitoringSnapshot(
            data_source=DataSourceType.SIMULATED,
            is_simulated=True,
            host_scope="simulated_demo",
            system_metrics=sys_metrics,
            http_health=http_result,
        )
