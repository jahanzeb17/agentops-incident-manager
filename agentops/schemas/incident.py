"""Pydantic v2 schemas for incident management, log parsing, and normalized inputs."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field

from agentops.schemas.monitoring import EventSeverity, MonitoringSnapshot


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class IncidentInputType(str, Enum):
    """Supported incident ingestion channels."""

    MONITORING_EVENT = "monitoring_event"
    MANUAL = "manual"
    LOG_UPLOAD = "log_upload"
    SAMPLE = "sample"


class IncidentStatus(str, Enum):
    """Lifecycle status of an incident in AgentOps."""

    OPEN = "Open"
    INVESTIGATING = "Investigating"
    AWAITING_APPROVAL = "Awaiting Approval"
    RESOLVED = "Resolved"
    ESCALATED = "Escalated"


class LogLevel(str, Enum):
    """Normalized log severity levels."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"
    UNKNOWN = "UNKNOWN"


class ParsedLogEntry(BaseModel):
    """Single parsed line from an uploaded or sample server log."""

    line_number: int = Field(ge=1)
    timestamp_raw: Optional[str] = None
    level: LogLevel = LogLevel.UNKNOWN
    message: str
    raw_line: str


class LogSummary(BaseModel):
    """Structured summary extracted from server logs."""

    filename: str
    total_lines: int = Field(ge=0)
    parsed_entries_count: int = Field(ge=0)
    error_count: int = Field(ge=0)
    warning_count: int = Field(ge=0)
    critical_count: int = Field(ge=0)
    detected_patterns: List[str] = Field(default_factory=list)
    sample_error_lines: List[str] = Field(default_factory=list)


class IncidentInput(BaseModel):
    """Normalized incident payload passed into the LangGraph workflow."""

    incident_id: str = Field(default_factory=lambda: f"inc-{uuid4().hex[:10]}")
    created_at: datetime = Field(default_factory=utc_now)
    input_type: IncidentInputType
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=3)
    affected_service: Optional[str] = None
    source_event_id: Optional[str] = None
    monitoring_snapshot: Optional[MonitoringSnapshot] = None
    log_summary: Optional[LogSummary] = None
    raw_logs: Optional[str] = None
    is_simulated: bool = False
    metadata: Dict[str, str] = Field(default_factory=dict)


class IncidentRecord(BaseModel):
    """Tracked incident record stored in IncidentManager."""

    incident_id: str
    status: IncidentStatus = IncidentStatus.OPEN
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    incident_input: IncidentInput
    severity: Optional[EventSeverity] = None
    category: Optional[str] = None
    priority: Optional[str] = None
    resolution_summary: Optional[str] = None
