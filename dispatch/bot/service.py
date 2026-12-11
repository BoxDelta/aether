"""``python -m dispatch.bot``: start the bot (ADR-042 decision 1).

Its own entry point, not ``python -m dispatch bot``: that would load the dispatcher's other
modules into the process that holds the signing key. Everything the bot loads is in
``dispatch/bot/`` and ``dispatch/proof.py``, plus ``httpx``, ``cryptography`` and ``discord``.
"""

import importlib
import logging
import sys
from collections.abc import Callable
from pathlib import Path

from dispatch.bot import core
from dispatch.bot import log as bot_log
from dispatch.bot.config import (
    BOT_ENV,
    KEY_FILE,
    BotConfigError,
    BotSettings,
    load_private_key,
    load_settings,
)
from dispatch.bot.github import BotGitHub

Runner = Callable[[BotSettings, core.Bot], None]
FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def _discord_runner() -> Runner:
    module = importlib.import_module("dispatch.bot.discord_app")
    runner: Runner = module.run
    return runner


def main(env_path: Path = BOT_ENV, key_path: Path = KEY_FILE, runner: Runner | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format=FORMAT, stream=sys.stderr, force=True)
    for name in ("discord", "discord.http", "discord.gateway", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(
            logging.INFO if name.startswith("discord") else logging.WARNING
        )
    try:
        settings = load_settings(env_path)
        signing_key = load_private_key(key_path)
    except BotConfigError as exc:
        print(f"aether-bot: {exc}", file=sys.stderr)
        return 2
    undo = bot_log.install_everywhere(settings.secrets())  # before any network use
    github = BotGitHub(settings.github_token)
    try:
        run = runner if runner is not None else _discord_runner()
        run(settings, core.Bot(settings, signing_key, github))
    except ImportError:
        print("aether-bot: discord.py is not installed", file=sys.stderr)
        return 2
    finally:
        github.close()
        undo()
    return 0
