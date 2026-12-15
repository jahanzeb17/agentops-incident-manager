"""Pydantic v2 schemas for server monitoring, health checks, thresholds, and events."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class DataSourceType(str, Enum):
    """Distinguishes real host/HTTP measurements from simulated demo data."""

    REAL = "real"
    SIMULATED = "simulated"


class EventSeverity(str, Enum):
    """Incident/anomaly severity levels aligned with AgentOps triage."""

    LOW = "Low"
    MEDIUM = "Medium"
    HIGH = "High"
    CRITICAL = "Critical"


class SimulatedScenario(str, Enum):
    """Explicitly labeled demo scenarios for testing and demonstration."""

    HEALTHY = "healthy"
    HIGH_CPU = "high_cpu"
    MEMORY_PRESSURE = "memory_pressure"
    DISK_CRITICAL = "disk_critical"
    HTTP_500_LATENCY = "http_500_latency"


class NetworkStats(BaseModel):
    """Network I/O counters collected via psutil."""

    bytes_sent: int = Field(ge=0)
    bytes_recv: int = Field(ge=0)
    packets_sent: int = Field(ge=0)
    packets_recv: int = Field(ge=0)
    errin: int = Field(ge=0, default=0)
    errout: int = Field(ge=0, default=0)


class SystemMetrics(BaseModel):
    """Host resource utilization metrics."""

    cpu_percent: float = Field(ge=0.0, le=100.0)
    ram_percent: float = Field(ge=0.0, le=100.0)
    ram_used_mb: float = Field(ge=0.0)
    ram_total_mb: float = Field(gt=0.0)
    disk_percent: float = Field(ge=0.0, le=100.0)
    disk_used_gb: float = Field(ge=0.0)
    disk_total_gb: float = Field(gt=0.0)
    network: NetworkStats
    data_source: DataSourceType = DataSourceType.REAL
    collected_at: datetime = Field(default_factory=utc_now)


class HttpHealthResult(BaseModel):
    """HTTP endpoint health check result collected via requests."""

    target_url: str = Field(min_length=1)
    status_code: Optional[int] = Field(default=None, ge=100, le=599)
    response_time_ms: Optional[float] = Field(default=None, ge=0.0)
    is_healthy: bool
    error_message: Optional[str] = None
    data_source: DataSourceType = DataSourceType.REAL
    checked_at: datetime = Field(default_factory=utc_now)


class MonitoringSnapshot(BaseModel):
    """Point-in-time snapshot combining system metrics and optional HTTP health."""

    snapshot_id: str = Field(default_factory=lambda: f"snap-{uuid4().hex[:10]}")
    timestamp: datetime = Field(default_factory=utc_now)
    data_source: DataSourceType
    is_simulated: bool
    host_scope: str = Field(
        default="local_host",
        description="Explicitly identifies whether metrics come from local_host or simulated_demo.",
    )
    system_metrics: SystemMetrics
    http_health: Optional[HttpHealthResult] = None

    @model_validator(mode="after")
    def validate_source_consistency(self) -> "MonitoringSnapshot":
        expected_sim = self.data_source == DataSourceType.SIMULATED
        if self.is_simulated != expected_sim:
            raise ValueError(
                "is_simulated must be True if and only if data_source is 'simulated'."
            )
        return self


class MonitoringThresholds(BaseModel):
    """Configurable warning and critical thresholds for anomaly detection."""

    cpu_warning: float = Field(default=75.0, ge=1.0, le=100.0)
    cpu_critical: float = Field(default=90.0, ge=1.0, le=100.0)
    ram_warning: float = Field(default=80.0, ge=1.0, le=100.0)
    ram_critical: float = Field(default=92.0, ge=1.0, le=100.0)
    disk_warning: float = Field(default=80.0, ge=1.0, le=100.0)
    disk_critical: float = Field(default=95.0, ge=1.0, le=100.0)
    response_time_warning_ms: float = Field(default=1000.0, gt=0.0)
    response_time_critical_ms: float = Field(default=3000.0, gt=0.0)
    expected_http_statuses: List[int] = Field(default_factory=lambda: [200, 201, 204])

    @model_validator(mode="after")
    def validate_threshold_ordering(self) -> "MonitoringThresholds":
        pairs = [
            ("cpu_warning", self.cpu_warning, "cpu_critical", self.cpu_critical),
            ("ram_warning", self.ram_warning, "ram_critical", self.ram_critical),
            ("disk_warning", self.disk_warning, "disk_critical", self.disk_critical),
            (
                "response_time_warning_ms",
                self.response_time_warning_ms,
                "response_time_critical_ms",
                self.response_time_critical_ms,
            ),
        ]
        for w_name, w_val, c_name, c_val in pairs:
            if w_val >= c_val:
                raise ValueError(f"{w_name} ({w_val}) must be less than {c_name} ({c_val}).")
        return self


class AnomalyFinding(BaseModel):
    """Individual threshold breach or HTTP health failure."""

    metric_name: str
    category: str
    severity: EventSeverity
    observed_value: str
    threshold_value: str
    message: str


class MonitoringEvent(BaseModel):
    """Structured monitoring event emitted when anomalies are detected."""

    event_id: str = Field(default_factory=lambda: f"evt-{uuid4().hex[:10]}")
    snapshot_id: str
    timestamp: datetime = Field(default_factory=utc_now)
    data_source: DataSourceType
    is_simulated: bool
    severity: EventSeverity
    title: str
    summary: str
    anomalies: List[AnomalyFinding] = Field(min_length=1)
    snapshot: MonitoringSnapshot
