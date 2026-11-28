"""Logging for the bot (ADR-042 decision 11): IDs and counts only, never task text, never the
signature. A filter hides the Discord token and the GitHub token if one ever reaches a log
line (for example from a library's debug output)."""

import logging
from collections.abc import Iterable

MARKER = "[redacted]"
MIN_SECRET = 8  # shorter values would redact ordinary words


def redact(text: str, secrets: Iterable[str]) -> str:
    for secret in sorted((s for s in secrets if len(s) >= MIN_SECRET), key=len, reverse=True):
        text = text.replace(secret, MARKER)
    return text


class Redactor(logging.Filter):
    """Replaces every secret in a record's message and arguments before it is written."""

    def __init__(self, secrets: Iterable[str]) -> None:
        super().__init__()
        self._secrets = tuple(secrets)

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(str(record.getMessage()), self._secrets)
        record.args = ()
        if record.exc_info:
            # A traceback can carry a secret in a message; drop the chain, keep the type.
            record.msg = (
                f"{record.msg} ({record.exc_info[0].__name__ if record.exc_info[0] else 'error'})"
            )
            record.exc_info = None
            record.exc_text = None
        return True


def install(logger: logging.Logger, secrets: Iterable[str]) -> None:
    """Attach the redactor to every handler of ``logger`` (and to the logger itself)."""
    redactor = Redactor(secrets)
    logger.addFilter(redactor)
    for handler in logger.handlers:
        handler.addFilter(redactor)
