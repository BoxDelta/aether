"""`python -m dispatch.bot` start-up (ADR-042 decision 1): files, redaction, clean shutdown."""

import logging
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dispatch.bot import core, service
from dispatch.bot.config import BotSettings

ENV = """\
BOT_OWNER_DISCORD_ID=111111111111111111
BOT_GUILD_ID=222222222222222222
BOT_CHANNEL_ID=333333333333333333
DISCORD_BOT_TOKEN=fake-discord-token-1
BOT_GITHUB_TOKEN=fake-github-token-2
"""


def files(tmp_path: Path) -> tuple[Path, Path]:
    tmp_path.chmod(0o700)
    env = tmp_path / "bot.env"
    env.write_text(ENV)
    env.chmod(0o600)
    key = tmp_path / "proof.key"
    key.write_bytes(
        Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    key.chmod(0o600)
    return env, key


def test_it_loads_the_files_builds_the_bot_and_runs(tmp_path: Path) -> None:
    env, key = files(tmp_path)
    seen: list[tuple[BotSettings, core.Bot]] = []
    code = service.main(env, key, lambda settings, bot: seen.append((settings, bot)))
    assert code == 0 and len(seen) == 1
    assert seen[0][0].owner_id == 111111111111111111


def test_missing_or_unsafe_files_stop_it_with_a_message_without_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env, key = files(tmp_path)
    env.chmod(0o644)
    assert service.main(env, key, lambda *_: None) == 2
    err = capsys.readouterr().err
    assert "mode 600" in err and "fake-" not in err

    assert service.main(tmp_path / "nope.env", key, lambda *_: None) == 2
    assert "missing" in capsys.readouterr().err


def test_secrets_are_redacted_while_it_runs_and_the_log_setup_is_undone(tmp_path: Path) -> None:
    env, key = files(tmp_path)
    factory, hook = logging.getLogRecordFactory(), sys.excepthook
    lines: list[str] = []

    class Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(record.getMessage())

    def runner(settings: BotSettings, bot: core.Bot) -> None:
        handler = Collect()
        logger = logging.getLogger("discord.http")
        logger.addHandler(handler)
        try:
            logger.warning("request with %s failed", settings.discord_token)
        finally:
            logger.removeHandler(handler)

    assert service.main(env, key, runner) == 0
    assert lines == ["request with [redacted] failed"]
    assert logging.getLogRecordFactory() is factory and sys.excepthook is hook


def test_without_discord_it_says_so_and_stops(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env, key = files(tmp_path)

    def no_discord(settings: BotSettings, bot: core.Bot) -> None:
        raise ImportError("No module named 'discord'")

    assert service.main(env, key, no_discord) == 2
    assert "discord.py is not installed" in capsys.readouterr().err
