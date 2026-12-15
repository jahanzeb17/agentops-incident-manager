"""Application configuration and centralized logging setup for AgentOps."""

from __future__ import annotations

import logging
import sys
from typing import Optional


LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def get_logger(name: str, level: int = logging.INFO) -> logging.Logger:
    """Return a configured logger that writes to stdout (Streamlit Cloud friendly)."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT))
        logger.addHandler(handler)
        logger.propagate = False
    logger.setLevel(level)
    return logger


DEFAULT_DISK_PATH: str = "/"
DEFAULT_HTTP_TIMEOUT_SECONDS: float = 5.0
DEFAULT_POLL_INTERVAL_SECONDS: float = 15.0
MAX_IN_MEMORY_HISTORY: int = 200


def get_secret(key: str, default: Optional[str] = None) -> Optional[str]:
    """Safely read a configuration secret from Streamlit secrets or environment."""
    import os

    try:
        import streamlit as st  # type: ignore

        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass
    return os.environ.get(key, default)
