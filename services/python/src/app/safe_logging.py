"""
DSGVO-compliant safe logging module.
Filters PII and sensitive data from all log output.
"""

import logging
import re
import hashlib
from typing import Any, Optional
from functools import lru_cache

from .config import get_config


# Patterns for PII detection
PII_PATTERNS = [
    # Email addresses
    (re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'), '[EMAIL]'),
    # German phone numbers
    (re.compile(r'\b(?:\+49|0049|0)[1-9][0-9]{1,14}\b'), '[PHONE]'),
    # IP addresses
    (re.compile(r'\b(?:\d{1,3}\.){3}\d{1,3}\b'), '[IP]'),
    # Credit card patterns
    (re.compile(r'\b(?:\d{4}[- ]?){3}\d{4}\b'), '[CARD]'),
    # IBAN
    (re.compile(r'\b[A-Z]{2}\d{2}[A-Z0-9]{4,30}\b'), '[IBAN]'),
    # German ID numbers (Personalausweisnummer)
    (re.compile(r'\b[CFGHJKLMNPRTVWXYZ0-9]{9}\b'), '[ID]'),
    # File paths with user directories
    (re.compile(r'/(?:home|Users)/[^/\s]+'), '/[USER_PATH]'),
]

# Sensitive field names to redact
SENSITIVE_FIELDS = {
    'password', 'passwd', 'secret', 'token', 'api_key', 'apikey',
    'authorization', 'auth', 'credential', 'private_key', 'privatekey',
    'ssn', 'social_security', 'tax_id', 'birth_date', 'birthdate',
    'name', 'firstname', 'lastname', 'surname', 'address', 'street',
}


class SafeLogFilter(logging.Filter):
    """Filter that redacts PII from log records."""

    def __init__(self, name: str = "", safe_mode: bool = True):
        super().__init__(name)
        self.safe_mode = safe_mode

    def filter(self, record: logging.LogRecord) -> bool:
        if self.safe_mode:
            record.msg = self._sanitize(str(record.msg))
            if record.args:
                record.args = tuple(
                    self._sanitize(str(arg)) if isinstance(arg, str) else arg
                    for arg in record.args
                )
        return True

    def _sanitize(self, text: str) -> str:
        """Remove PII patterns from text."""
        result = text
        for pattern, replacement in PII_PATTERNS:
            result = pattern.sub(replacement, result)
        return result


class SafeLogFormatter(logging.Formatter):
    """Formatter that ensures consistent, safe output."""

    def __init__(self, include_job_id: bool = True):
        fmt = "%(asctime)s | %(levelname)-8s | %(name)s"
        if include_job_id:
            fmt += " | job=%(job_id)s"
        fmt += " | %(message)s"
        super().__init__(fmt, datefmt="%Y-%m-%d %H:%M:%S")

    def format(self, record: logging.LogRecord) -> str:
        if not hasattr(record, 'job_id'):
            record.job_id = '-'
        return super().format(record)


class JobContextAdapter(logging.LoggerAdapter):
    """Logger adapter that includes job context in all messages."""

    def __init__(self, logger: logging.Logger, job_id: str):
        super().__init__(logger, {'job_id': anonymize_id(job_id)})

    def process(self, msg: str, kwargs: dict) -> tuple[str, dict]:
        kwargs.setdefault('extra', {}).update(self.extra)
        return msg, kwargs


@lru_cache(maxsize=1000)
def anonymize_id(identifier: str) -> str:
    """Create a consistent but anonymized version of an identifier."""
    if not get_config().security.safe_logging:
        return identifier
    # Keep first 4 chars, hash the rest
    prefix = identifier[:4] if len(identifier) > 4 else identifier[:2]
    suffix = hashlib.sha256(identifier.encode()).hexdigest()[:8]
    return f"{prefix}_{suffix}"


def sanitize_dict(data: dict, depth: int = 0, max_depth: int = 10) -> dict:
    """Recursively sanitize a dictionary, removing sensitive fields."""
    if depth > max_depth:
        return {"_truncated": True}

    config = get_config()
    if not config.security.safe_logging:
        return data

    result = {}
    for key, value in data.items():
        key_lower = key.lower().replace('-', '_')

        # Check for sensitive field names
        if any(sensitive in key_lower for sensitive in SENSITIVE_FIELDS):
            result[key] = '[REDACTED]'
        elif isinstance(value, dict):
            result[key] = sanitize_dict(value, depth + 1, max_depth)
        elif isinstance(value, list):
            result[key] = [
                sanitize_dict(item, depth + 1, max_depth) if isinstance(item, dict)
                else _sanitize_value(item)
                for item in value
            ]
        else:
            result[key] = _sanitize_value(value)

    return result


def _sanitize_value(value: Any) -> Any:
    """Sanitize a single value."""
    if isinstance(value, str):
        result = value
        for pattern, replacement in PII_PATTERNS:
            result = pattern.sub(replacement, result)
        return result
    return value


def setup_logging(
    level: Optional[str] = None,
    safe_mode: Optional[bool] = None
) -> logging.Logger:
    """Set up the root logger with safe defaults."""
    config = get_config()

    level = level or config.log_level
    safe_mode = safe_mode if safe_mode is not None else config.security.safe_logging

    # Create root logger
    root_logger = logging.getLogger("voxdrop")
    root_logger.setLevel(getattr(logging, level.upper()))

    # Remove existing handlers
    root_logger.handlers.clear()

    # Console handler with safe filter
    console_handler = logging.StreamHandler()
    console_handler.setLevel(getattr(logging, level.upper()))
    console_handler.setFormatter(SafeLogFormatter())
    console_handler.addFilter(SafeLogFilter(safe_mode=safe_mode))
    root_logger.addHandler(console_handler)

    # Disable propagation to avoid duplicate logs
    root_logger.propagate = False

    return root_logger


from typing import Union

def get_logger(name: str, job_id: Optional[str] = None) -> Union[logging.Logger, JobContextAdapter]:
    """Get a logger instance, optionally bound to a job context."""
    logger = logging.getLogger(f"voxdrop.{name}")

    if job_id:
        return JobContextAdapter(logger, job_id)

    return logger


# Convenience function for structured logging
def log_event(
    logger: logging.Logger,
    level: str,
    event: str,
    **kwargs
) -> None:
    """Log a structured event with sanitized data."""
    sanitized = sanitize_dict(kwargs)
    msg = f"{event} | {' | '.join(f'{k}={v}' for k, v in sanitized.items())}"
    getattr(logger, level.lower())(msg)
