"""The bot's remembered state and its log redactor (ADR-042 decisions 8 and 11)."""

import logging
import stat
from pathlib import Path

import pytest

from dispatch.bot import log as bot_log
from dispatch.bot import state


def test_a_missing_state_file_is_an_empty_state(tmp_path: Path) -> None:
    assert state.load(tmp_path / "s.json") == state.BotState()


def test_state_round_trips_atomically_with_mode_600(tmp_path: Path) -> None:
    path = tmp_path / "bot" / "s.json"
    saved = state.BotState({"7": 100.0}, [100.0, 200.0])
    state.save(saved, path)
    assert state.load(path) == saved
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert [p.name for p in path.parent.iterdir()] == ["s.json"]  # no temp file left behind


@pytest.mark.parametrize("content", ["not json", "[]", '{"served": 1, "issued": []}', "{}"])
def test_a_broken_state_file_is_an_error(tmp_path: Path, content: str) -> None:
    path = tmp_path / "s.json"
    path.write_text(content)
    with pytest.raises(state.BotStateError):
        state.load(path)


def test_five_an_hour(tmp_path: Path) -> None:
    s = state.BotState()
    for i in range(5):
        assert not s.over_limit(1000.0 + i)
        s.record(i, 1000.0 + i)
    assert s.over_limit(1100.0)
    assert not s.over_limit(1000.0 + 3600.0 + 10)


def test_served_interactions_are_forgotten_after_a_day_and_capped() -> None:
    s = state.BotState()
    s.record(1, 0.0)
    s.prune(state.KEEP_SERVED_S + 1)
    assert not s.already_served(1)
    for i in range(state.MAX_SERVED + 50):
        s.record(10_000 + i, 100.0 + i)
    assert len(s.served) == state.MAX_SERVED
    assert s.already_served(10_000 + state.MAX_SERVED + 49)  # the newest are kept


def test_redact_hides_secrets_and_leaves_short_words_alone() -> None:
    text = "token fake-discord-token-1 and fake-github-token-2, also abc"
    out = bot_log.redact(text, ["fake-discord-token-1", "fake-github-token-2", "abc"])
    assert out == "token [redacted] and [redacted], also abc"


class Collect(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))


def test_the_filter_cleans_messages_arguments_and_tracebacks() -> None:
    logger = logging.getLogger("aether.bot.test_redactor")
    logger.propagate = False  # keep this test's logger and handler to itself
    handler = Collect()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    bot_log.install(logger, ["fake-discord-token-1"])
    try:
        try:
            raise ValueError("boom fake-discord-token-1")
        except ValueError:
            logger.error("failed with %s", "fake-discord-token-1", exc_info=True)
        logger.info("plain %s", "fake-discord-token-1")
    finally:
        logger.removeHandler(handler)
    text = "\n".join(handler.lines)
    assert "fake-discord-token-1" not in text and "[redacted]" in text
    assert "ValueError" in text  # the type is kept, the message and traceback are not


def test_every_logger_is_cleaned_including_children_and_late_handlers() -> None:
    undo = bot_log.install_everywhere(["fake-discord-token-1"])
    try:
        late = Collect()
        late.setFormatter(logging.Formatter("%(message)s"))
        child = logging.getLogger("httpx.test_cleaned")
        child.propagate = False
        child.addHandler(late)  # a handler added after install, on a child logger
        child.setLevel(logging.DEBUG)
        child.info("sent %s to GitHub", "fake-discord-token-1")
        child.info("Authorization: Bearer abcdefgh12345678")
        try:
            raise RuntimeError("leaks fake-discord-token-1")
        except RuntimeError:
            child.error("failed", exc_info=True)
    finally:
        undo()
    text = "\n".join(late.lines)
    assert "fake-discord-token-1" not in text and "abcdefgh12345678" not in text
    assert "RuntimeError" in text and "leaks" not in text


def test_a_log_call_with_bad_arguments_does_not_raise_in_the_factory() -> None:
    undo = bot_log.install_everywhere(["fake-discord-token-1"])
    try:
        record = logging.getLogger("x").makeRecord(
            "x", logging.INFO, "f", 1, "%d items", ("a",), None
        )
    finally:
        undo()
    assert record.getMessage() == "%d items"


def test_the_factory_and_the_hook_are_put_back_by_undo() -> None:
    import sys

    factory, hook = logging.getLogRecordFactory(), sys.excepthook
    undo = bot_log.install_everywhere(["fake-discord-token-1"])
    assert logging.getLogRecordFactory() is not factory and sys.excepthook is not hook
    undo()
    assert logging.getLogRecordFactory() is factory and sys.excepthook is hook


def test_the_uncaught_exception_hook_writes_only_the_type(
    capsys: pytest.CaptureFixture[str],
) -> None:
    import sys

    undo = bot_log.install_everywhere(["fake-discord-token-1"])
    try:
        sys.excepthook(ValueError, ValueError("fake-discord-token-1"), None)
    finally:
        undo()
    err = capsys.readouterr().err
    assert err.strip() == "uncaught ValueError"
