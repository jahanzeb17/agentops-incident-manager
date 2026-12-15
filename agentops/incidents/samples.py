"""Built-in sample incidents for demonstration and testing (explicitly marked simulated)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

from agentops.schemas.monitoring import SimulatedScenario


@dataclass(frozen=True)
class SampleIncidentSpec:
    """Definition of a built-in demonstration incident."""

    sample_id: str
    title: str
    description: str
    affected_service: str
    scenario: SimulatedScenario
    log_filename: str
    sample_logs: str


SAMPLE_INCIDENTS: Dict[str, SampleIncidentSpec] = {
    "http_500_latency": SampleIncidentSpec(
        sample_id="http_500_latency",
        title="Application Server HTTP 500 & High Latency",
        description="Application server returning HTTP 500 errors. Response time has increased significantly.",
        affected_service="web-api-gateway",
        scenario=SimulatedScenario.HTTP_500_LATENCY,
        log_filename="sample_http_500.log",
        sample_logs=(
            "2026-12-15T12:40:01Z INFO  web-api-gateway Health check started\n"
            "2026-12-15T12:40:12Z WARN  web-api-gateway Upstream DB query slow response: 2890ms\n"
            "2026-12-15T12:40:15Z ERROR web-api-gateway Connection pool exhausted while acquiring DB connection\n"
            "2026-12-15T12:40:16Z ERROR web-api-gateway GET /api/v1/orders returned HTTP 500 Internal Server Error (3420ms)\n"
            "2026-12-15T12:40:18Z CRITICAL web-api-gateway Request timeout threshold exceeded across 14 workers\n"
        ),
    ),
    "memory_oom_crash": SampleIncidentSpec(
        sample_id="memory_oom_crash",
        title="Worker Service Memory Exhaustion (503 Errors)",
        description="Background worker memory utilization spiked above 94%, triggering HTTP 503 Service Unavailable.",
        affected_service="async-worker-pool",
        scenario=SimulatedScenario.MEMORY_PRESSURE,
        log_filename="sample_oom_worker.log",
        sample_logs=(
            "2026-12-15T12:35:00Z INFO  async-worker-pool Processing batch job #8841\n"
            "2026-12-15T12:35:22Z WARN  async-worker-pool Heap usage at 88% of allocated limit\n"
            "2026-12-15T12:35:30Z ERROR async-worker-pool MemoryError: cannot allocate memory for cache buffer\n"
            "2026-12-15T12:35:31Z CRITICAL async-worker-pool Worker killed by OOM killer; returning HTTP 503 Service Unavailable\n"
        ),
    ),
    "disk_space_exhaustion": SampleIncidentSpec(
        sample_id="disk_space_exhaustion",
        title="Critical Disk Capacity on Application Volume",
        description="Disk usage reached 97.4%, causing log write failures and HTTP 500 errors on upload endpoints.",
        affected_service="storage-node-01",
        scenario=SimulatedScenario.DISK_CRITICAL,
        log_filename="sample_disk_full.log",
        sample_logs=(
            "2026-12-15T12:20:05Z WARN  storage-node-01 /var/log partition utilization at 92%\n"
            "2026-12-15T12:22:10Z ERROR storage-node-01 OSError: [Errno 28] No space left on device\n"
            "2026-12-15T12:22:11Z CRITICAL storage-node-01 Failed to flush session state; HTTP 500 Internal Server Error\n"
        ),
    ),
    "cpu_spike_runaway": SampleIncidentSpec(
        sample_id="cpu_spike_runaway",
        title="Sustained CPU Saturation Above 95%",
        description="API worker CPU utilization sustained above 95% with elevated response latency.",
        affected_service="compute-api-02",
        scenario=SimulatedScenario.HIGH_CPU,
        log_filename="sample_cpu_spike.log",
        sample_logs=(
            "2026-12-15T12:10:02Z WARN  compute-api-02 High load average detected; thread pool saturation at 94%\n"
            "2026-12-15T12:10:15Z ERROR compute-api-02 Worker timeout waiting for CPU scheduling slot (1450ms)\n"
        ),
    ),
}


def get_sample_spec(sample_id: str) -> SampleIncidentSpec:
    """Return a built-in sample incident spec by ID."""
    if sample_id not in SAMPLE_INCIDENTS:
        available = ", ".join(sorted(SAMPLE_INCIDENTS.keys()))
        raise KeyError(f"Unknown sample_id '{sample_id}'. Available samples: {available}")
    return SAMPLE_INCIDENTS[sample_id]
