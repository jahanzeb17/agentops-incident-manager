"""MonitoringService managing manual checks, periodic polling, and in-memory history."""

from __future__ import annotations

import threading
from collections import deque
from typing import Deque, List, Optional, Tuple

from agentops.config import DEFAULT_POLL_INTERVAL_SECONDS, MAX_IN_MEMORY_HISTORY, get_logger
from agentops.monitoring.collector import MetricsCollector
from agentops.monitoring.detector import AnomalyDetector
from agentops.schemas.monitoring import (
    MonitoringEvent,
    MonitoringSnapshot,
    MonitoringThresholds,
    SimulatedScenario,
)

logger = get_logger(__name__)


class MonitoringService:
    """Thread-safe in-memory monitoring coordinator compatible with Streamlit session state."""

    def __init__(
        self,
        collector: Optional[MetricsCollector] = None,
        thresholds: Optional[MonitoringThresholds] = None,
        max_history: int = MAX_IN_MEMORY_HISTORY,
    ) -> None:
        self.collector = collector or MetricsCollector()
        self.detector = AnomalyDetector(thresholds=thresholds)
        self._snapshots: Deque[MonitoringSnapshot] = deque(maxlen=max_history)
        self._events: Deque[MonitoringEvent] = deque(maxlen=max_history)
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None

    @property
    def thresholds(self) -> MonitoringThresholds:
        with self._lock:
            return self.detector.thresholds

    def update_thresholds(self, new_thresholds: MonitoringThresholds) -> None:
        with self._lock:
            self.detector.thresholds = new_thresholds
        logger.info("Updated monitoring thresholds: %s", new_thresholds.model_dump())

    def run_manual_check(
        self,
        target_url: Optional[str] = None,
        simulated_scenario: Optional[SimulatedScenario] = None,
    ) -> Tuple[MonitoringSnapshot, Optional[MonitoringEvent]]:
        """Execute a single health check (real by default, or simulated if explicitly specified)."""
        if simulated_scenario is not None:
            snapshot = self.collector.collect_simulated_snapshot(
                scenario=simulated_scenario,
                target_url=target_url or "http://demo-app.local/health",
            )
        else:
            snapshot = self.collector.collect_real_snapshot(target_url=target_url)

        with self._lock:
            event = self.detector.evaluate(snapshot)
            self._snapshots.append(snapshot)
            if event is not None:
                self._events.append(event)

        return snapshot, event

    def start_periodic_monitoring(
        self,
        interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
        target_url: Optional[str] = None,
        simulated_scenario: Optional[SimulatedScenario] = None,
    ) -> bool:
        """Start background periodic monitoring while the application is active."""
        with self._lock:
            if self._worker_thread is not None and self._worker_thread.is_alive():
                return False
            self._stop_event.clear()

            def _poll_loop() -> None:
                logger.info(
                    "Periodic monitoring started (interval=%.1fs, simulated=%s)",
                    interval_seconds,
                    simulated_scenario is not None,
                )
                while not self._stop_event.is_set():
                    try:
                        self.run_manual_check(
                            target_url=target_url,
                            simulated_scenario=simulated_scenario,
                        )
                    except Exception as exc:
                        logger.error("Periodic monitoring check failed: %s", exc)
                    self._stop_event.wait(timeout=max(0.1, interval_seconds))
                logger.info("Periodic monitoring stopped.")

            self._worker_thread = threading.Thread(
                target=_poll_loop,
                name="agentops-monitor",
                daemon=True,
            )
            self._worker_thread.start()
            return True

    def stop_periodic_monitoring(self, timeout_seconds: float = 2.0) -> None:
        """Signal the background monitoring thread to stop and wait briefly."""
        self._stop_event.set()
        with self._lock:
            thread = self._worker_thread
            self._worker_thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout_seconds)

    def is_monitoring_active(self) -> bool:
        with self._lock:
            return self._worker_thread is not None and self._worker_thread.is_alive()

    def get_latest_snapshot(self) -> Optional[MonitoringSnapshot]:
        with self._lock:
            return self._snapshots[-1] if self._snapshots else None

    def get_recent_snapshots(self, limit: int = 50) -> List[MonitoringSnapshot]:
        with self._lock:
            items = list(self._snapshots)
        return items[-limit:] if limit > 0 else []

    def get_recent_events(self, limit: int = 50) -> List[MonitoringEvent]:
        with self._lock:
            items = list(self._events)
        return items[-limit:] if limit > 0 else []

    def clear_history(self) -> None:
        with self._lock:
            self._snapshots.clear()
            self._events.clear()
