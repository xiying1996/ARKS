"""Tracing system for distributed request tracking."""

import logging
import sys
import time
import uuid
from contextvars import ContextVar
from typing import Any, Optional

# Context variable for trace_id - safe for async/coroutine environments
_current_trace_id: ContextVar[Optional[str]] = ContextVar("trace_id", default=None)


def generate_trace_id() -> str:
    """Generate a new unique trace_id."""
    timestamp = int(time.time() * 1000)
    unique_part = uuid.uuid4().hex[:8]
    return f"{timestamp}-{unique_part}"


def set_trace_id(trace_id: str) -> None:
    """Set the trace_id for the current async context."""
    _current_trace_id.set(trace_id)


def get_trace_id() -> Optional[str]:
    """Get the current trace_id from async context."""
    return _current_trace_id.get()


def clear_trace_id() -> None:
    """Clear the trace_id from current async context."""
    _current_trace_id.set(None)


class StructuredLogger:
    """
    Structured logger with automatic trace_id injection.

    All logs are automatically prefixed with the current trace_id,
    making it easy to filter logs for a specific query across all
    concurrent shards.
    """

    def __init__(self, name: str):
        self.name = name
        self._logger = logging.getLogger(name)
        self._logger.setLevel(logging.DEBUG)

    def _format_message(self, trace_id: str, msg: str, **kwargs: Any) -> str:
        """Format message with trace_id and optional key-value pairs."""
        parts = [f"[{trace_id}] [{self.name}] {msg}"]
        if kwargs:
            for k, v in kwargs.items():
                if isinstance(v, (list, dict)):
                    parts.append(f"{k}={repr(v)[:200]}")
                elif isinstance(v, float):
                    parts.append(f"{k}={round(v, 4)}")
                else:
                    parts.append(f"{k}={v}")
        return " | ".join(parts)

    def debug(self, msg: str, **kwargs: Any) -> None:
        """Log debug message."""
        trace_id = kwargs.pop("trace_id", None) or get_trace_id() or "NO_TRACE"
        self._logger.debug(self._format_message(trace_id, msg, **kwargs))

    def info(self, msg: str, **kwargs: Any) -> None:
        """Log info message."""
        trace_id = kwargs.pop("trace_id", None) or get_trace_id() or "NO_TRACE"
        self._logger.info(self._format_message(trace_id, msg, **kwargs))

    def warning(self, msg: str, **kwargs: Any) -> None:
        """Log warning message."""
        trace_id = kwargs.pop("trace_id", None) or get_trace_id() or "NO_TRACE"
        self._logger.warning(self._format_message(trace_id, msg, **kwargs))

    def error(self, msg: str, **kwargs: Any) -> None:
        """Log error message."""
        trace_id = kwargs.pop("trace_id", None) or get_trace_id() or "NO_TRACE"
        self._logger.error(self._format_message(trace_id, msg, **kwargs))


def create_logger(name: str) -> StructuredLogger:
    """Create a new structured logger instance."""
    return StructuredLogger(name)


def configure_logging(level: str = "DEBUG") -> None:
    """
    Configure the global logging system.

    Args:
        level: Log level (DEBUG, INFO, WARNING, ERROR)
    """
    log_level = getattr(logging, level.upper(), logging.DEBUG)

    # Configure the root logger to catch all logs
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Remove existing handlers to avoid duplicates
    root_logger.handlers.clear()

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(log_level)
    formatter = logging.Formatter("%(message)s")
    handler.setFormatter(formatter)
    root_logger.addHandler(handler)


class TraceContext:
    """
    Context manager for creating a trace scope.

    Usage:
        with TraceContext("my_operation"):
            # all logs here have the same trace_id
            logger.info("doing something")
    """

    def __init__(self, name: str, trace_id: Optional[str] = None):
        self.name = name
        self.trace_id = trace_id or generate_trace_id()
        self.logger = create_logger(name)

    def __enter__(self) -> "TraceContext":
        set_trace_id(self.trace_id)
        self.logger.debug("Trace started")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if exc_type:
            self.logger.error(f"Trace ended with error: {exc_type.__name__}: {exc_val}")
        else:
            self.logger.debug("Trace completed")
        clear_trace_id()
