"""Server log validation and structured parsing for .log and .txt files."""

from __future__ import annotations

import os
import re
from typing import List, Tuple, Union

from agentops.config import get_logger
from agentops.schemas.incident import LogLevel, LogSummary, ParsedLogEntry

logger = get_logger(__name__)

ALLOWED_LOG_EXTENSIONS = {".log", ".txt"}
MAX_LOG_BYTES = 5 * 1024 * 1024  # 5 MB Streamlit-safe in-memory limit
MAX_SAMPLE_ERROR_LINES = 25

_TIMESTAMP_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?)"
)
_LEVEL_RE = re.compile(r"\b(CRITICAL|FATAL|ERROR|ERR|WARNING|WARN|INFO|DEBUG)\b", re.IGNORECASE)

_PATTERN_RULES: List[Tuple[str, re.Pattern[str]]] = [
    ("HTTP 5xx Server Error", re.compile(r"\b5\d{2}\b|Internal Server Error|Bad Gateway|Service Unavailable", re.I)),
    ("High Latency / Timeout", re.compile(r"\b(timeout|timed out|deadline exceeded|slow response|latency)\b", re.I)),
    ("Memory / OOM Pressure", re.compile(r"\b(out of memory|oom|MemoryError|cannot allocate memory|heap)\b", re.I)),
    ("Disk / Storage Full", re.compile(r"\b(no space left on device|disk full|ENOSPC|read-only file system)\b", re.I)),
    ("Database / Connection Failure", re.compile(r"\b(connection refused|connection reset|pool exhausted|deadlock|ECONNREFUSED)\b", re.I)),
    ("CPU / Thread Saturation", re.compile(r"\b(cpu|thread pool|worker timeout|starvation|high load)\b", re.I)),
    ("Unhandled Exception / Traceback", re.compile(r"\b(traceback|exception|unhandled|segfault)\b", re.I)),
]


def _normalize_level(raw_level: str) -> LogLevel:
    upper = raw_level.upper()
    if upper in ("CRITICAL", "FATAL"):
        return LogLevel.CRITICAL
    if upper in ("ERROR", "ERR"):
        return LogLevel.ERROR
    if upper in ("WARNING", "WARN"):
        return LogLevel.WARNING
    if upper == "INFO":
        return LogLevel.INFO
    if upper == "DEBUG":
        return LogLevel.DEBUG
    return LogLevel.UNKNOWN


class LogParser:
    """Validates and extracts structured entries and anomaly patterns from server logs."""

    @staticmethod
    def validate_and_decode(filename: str, content: Union[str, bytes]) -> str:
        """Validate extension and size, returning decoded UTF-8 text."""
        _, ext = os.path.splitext(filename.lower())
        if ext not in ALLOWED_LOG_EXTENSIONS:
            raise ValueError(
                f"Unsupported log file extension '{ext or '(none)'}'. Allowed: {sorted(ALLOWED_LOG_EXTENSIONS)}."
            )

        if isinstance(content, bytes):
            if len(content) > MAX_LOG_BYTES:
                raise ValueError(f"Log file '{filename}' exceeds maximum allowed size of {MAX_LOG_BYTES // (1024 * 1024)} MB.")
            text = content.decode("utf-8", errors="replace")
        else:
            encoded_len = len(content.encode("utf-8", errors="replace"))
            if encoded_len > MAX_LOG_BYTES:
                raise ValueError(f"Log file '{filename}' exceeds maximum allowed size of {MAX_LOG_BYTES // (1024 * 1024)} MB.")
            text = content

        if not text.strip():
            raise ValueError(f"Log file '{filename}' is empty.")
        return text

    @classmethod
    def parse(
        cls,
        filename: str,
        content: Union[str, bytes],
        max_entries: int = 500,
    ) -> Tuple[LogSummary, List[ParsedLogEntry], str]:
        """Parse server logs into a LogSummary, capped ParsedLogEntry list, and raw text."""
        text = cls.validate_and_decode(filename, content)
        lines = text.splitlines()

        entries: List[ParsedLogEntry] = []
        error_count = 0
        warning_count = 0
        critical_count = 0
        sample_errors: List[str] = []
        matched_patterns: List[str] = []
        seen_patterns = set()

        for idx, raw_line in enumerate(lines, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue

            ts_match = _TIMESTAMP_RE.match(stripped)
            timestamp_raw = ts_match.group("ts") if ts_match else None

            lvl_match = _LEVEL_RE.search(stripped)
            level = _normalize_level(lvl_match.group(1)) if lvl_match else LogLevel.UNKNOWN

            if level == LogLevel.CRITICAL:
                critical_count += 1
            elif level == LogLevel.ERROR:
                error_count += 1
            elif level == LogLevel.WARNING:
                warning_count += 1

            if level in (LogLevel.CRITICAL, LogLevel.ERROR) and len(sample_errors) < MAX_SAMPLE_ERROR_LINES:
                sample_errors.append(stripped)

            for pattern_name, pattern_re in _PATTERN_RULES:
                if pattern_name not in seen_patterns and pattern_re.search(stripped):
                    seen_patterns.add(pattern_name)
                    matched_patterns.append(pattern_name)

            if len(entries) < max_entries:
                entries.append(
                    ParsedLogEntry(
                        line_number=idx,
                        timestamp_raw=timestamp_raw,
                        level=level,
                        message=stripped,
                        raw_line=raw_line,
                    )
                )

        summary = LogSummary(
            filename=filename,
            total_lines=len(lines),
            parsed_entries_count=len(entries),
            error_count=error_count,
            warning_count=warning_count,
            critical_count=critical_count,
            detected_patterns=matched_patterns,
            sample_error_lines=sample_errors,
        )
        logger.info(
            "Parsed log '%s': total=%d critical=%d error=%d warning=%d patterns=%s",
            filename,
            summary.total_lines,
            critical_count,
            error_count,
            warning_count,
            matched_patterns,
        )
        return summary, entries, text


def parse_server_logs(
    filename: str,
    content: Union[str, bytes],
    max_entries: int = 500,
) -> Tuple[LogSummary, List[ParsedLogEntry], str]:
    """Convenience wrapper around LogParser.parse."""
    return LogParser.parse(filename=filename, content=content, max_entries=max_entries)
