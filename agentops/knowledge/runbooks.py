"""Built-in IT troubleshooting runbooks seeded into the in-memory Knowledge Base."""

from __future__ import annotations

from typing import Dict, Tuple

BUILTIN_RUNBOOKS: Dict[str, Tuple[str, str]] = {
    "runbook_http_500_db_pool.md": (
        "HTTP 500 & Database Connection Pool Recovery Runbook",
        """# HTTP 500 & Database Connection Pool Recovery

## Symptoms
- Application gateway returns HTTP 500 Internal Server Error or HTTP 502/504.
- Response latency exceeds 1000-3000 ms.
- Logs show "Connection pool exhausted", "timeout", or "deadlock".

## Recommended Troubleshooting Procedures
1. Verify upstream database connectivity and active connection count.
2. Recycle or flush stale connections in the application DB connection pool.
3. Restart the degraded API worker pool gracefully to clear stuck threads.
4. Re-run HTTP health check and verify status returns 200 OK with latency < 500 ms.
""",
    ),
    "runbook_memory_oom.md": (
        "Memory Exhaustion & OOM Killer Runbook",
        """# Memory Exhaustion & OOM Killer Recovery

## Symptoms
- Host RAM utilization exceeds 90-92%.
- Logs report MemoryError, cannot allocate memory, or OOM killer events.
- Workers return HTTP 503 Service Unavailable during batch processing.

## Recommended Troubleshooting Procedures
1. Clear non-essential in-memory application caches to reclaim heap space.
2. Restart affected async worker processes with memory limits enforced.
3. Monitor RAM utilization for stabilization below 75% and verify HTTP 200 health.
""",
    ),
    "runbook_disk_capacity.md": (
        "Disk Space Exhaustion (ENOSPC) Runbook",
        """# Disk Space Exhaustion (ENOSPC) Recovery

## Symptoms
- Disk utilization exceeds 90-95%.
- Application logs report "No space left on device" (ENOSPC) and fail to flush session state.
- Upload or logging endpoints fail with HTTP 500.

## Recommended Troubleshooting Procedures
1. Rotate and compress old application log files in /var/log.
2. Purge expired temporary files and orphaned cache artifacts safely.
3. Confirm disk utilization drops below 80% and recheck application HTTP health.
""",
    ),
    "runbook_cpu_saturation.md": (
        "High CPU Utilization & Thread Contention Runbook",
        """# High CPU Utilization & Thread Contention Recovery

## Symptoms
- Sustained CPU utilization above 90%.
- Thread pool saturation and worker scheduling timeouts.
- Elevated request latency under normal traffic.

## Recommended Troubleshooting Procedures
1. Identify runaway worker threads or hot request loops.
2. Apply rate-limiting or shed non-critical background jobs temporarily.
3. Restart saturated compute workers to restore normal CPU headroom (< 75%).
""",
    ),
}
