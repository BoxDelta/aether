"""Logging for the bot (ADR-042 decision 11): IDs and counts only, never task text, never the
signature. Secrets are hidden wherever a log line comes from: a record factory cleans every
record (any logger, any handler, added now or later) as it is made, and the uncaught-exception
hook writes only the exception's type. A ``Redactor`` filter is also available for one logger."""

import logging
import re
import sys
from collections.abc import Callable, Iterable
from types import TracebackType
from typing import Any

MARKER = "[redacted]"
MIN_SECRET = 8  # shorter values would redact ordinary words
_BEARER = re.compile(r"(?i)\b(bearer|bot|token)\s+[A-Za-z0-9._~+/=-]{8,}")


def redact(text: str, secrets: Iterable[str]) -> str:
    for secret in sorted((s for s in secrets if len(s) >= MIN_SECRET), key=len, reverse=True):
        text = text.replace(secret, MARKER)
    return _BEARER.sub(lambda match: f"{match.group(1)} {MARKER}", text)


def _safe_message(msg: object, args: object) -> str:
    """The formatted message; a log call with bad arguments must not raise here."""
    try:
        return str(msg) % args if args else str(msg)
    except (TypeError, ValueError, KeyError):
        return str(msg)


def _clean(msg: object, args: object, exc_info: Any, secrets: tuple[str, ...]) -> tuple[str, Any]:
    text = redact(_safe_message(msg, args), secrets)
    if exc_info:
        # A traceback can carry a secret in a message: keep the type, drop the rest.
        kind = exc_info[0] if isinstance(exc_info, tuple) else type(exc_info)
        text = f"{text} ({getattr(kind, '__name__', 'error')})"
    return text, None


class Redactor(logging.Filter):
    """Replaces every secret in a record's message and arguments before it is written."""

    def __init__(self, secrets: Iterable[str]) -> None:
        super().__init__()
        self._secrets = tuple(secrets)

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg, _ = _clean(record.msg, record.args, record.exc_info, self._secrets)
        record.args, record.exc_info, record.exc_text = (), None, None
        return True


def install(logger: logging.Logger, secrets: Iterable[str]) -> None:
    """Attach the redactor to ``logger`` and to the handlers it has now."""
    redactor = Redactor(secrets)
    logger.addFilter(redactor)
    for handler in logger.handlers:
        handler.addFilter(redactor)


def install_everywhere(secrets: Iterable[str]) -> Callable[[], None]:
    """Clean every log record from every logger as it is created, and the uncaught-exception
    hook. Returns a function that undoes both (for tests)."""
    hidden = tuple(secrets)
    old_factory = logging.getLogRecordFactory()
    old_hook = sys.excepthook

    def factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
        record = old_factory(*args, **kwargs)
        record.msg, _ = _clean(record.msg, record.args, record.exc_info, hidden)
        record.args, record.exc_info, record.exc_text = (), None, None
        return record

    def hook(kind: type[BaseException], value: BaseException, trace: TracebackType | None) -> None:
        del value, trace  # a message can carry a secret; the type cannot
        print(f"uncaught {kind.__name__}", file=sys.stderr)

    logging.setLogRecordFactory(factory)
    sys.excepthook = hook

    def undo() -> None:
        logging.setLogRecordFactory(old_factory)
        sys.excepthook = old_hook

    return undo
