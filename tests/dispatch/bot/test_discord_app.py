"""The Discord layer's setup (ADR-042 decisions 1 to 4): intents, the one guild-only command,
leaving other servers. Needs `discord.py` (the `dispatch-bot` group); it is skipped, visibly,
where that group is not installed (Sentinel installs only `dispatch`)."""

import asyncio
from types import SimpleNamespace
from typing import Any, cast

import pytest

discord = pytest.importorskip("discord")

from dispatch.bot import discord_app  # noqa: E402
from dispatch.bot.config import BotSettings  # noqa: E402

SETTINGS = BotSettings(
    111111111111111111, 222222222222222222, 333333333333333333, "t" * 20, "g" * 20
)


class NoBot:
    def allowed(self, request: object) -> bool:
        return False

    def handle(self, request: object) -> None:
        raise AssertionError("never reached")


def client() -> discord_app.BotClient:
    return discord_app.BotClient(SETTINGS, NoBot())


def test_only_the_guilds_intent_is_on() -> None:
    intents = client().intents
    assert intents.guilds
    enabled = {name for name, value in intents if value}
    assert enabled == {"guilds"}  # no members, presence, messages or message content
    assert not intents.message_content and not intents.members and not intents.presences


def test_mentions_are_off_and_no_messages_are_cached() -> None:
    c = client()
    assert c.allowed_mentions is not None and not c.allowed_mentions.everyone
    assert not c.allowed_mentions.users and not c.allowed_mentions.roles
    assert list(c.cached_messages) == []


def test_the_one_command_exists_only_in_the_owners_server() -> None:
    c = client()
    assert c.tree.get_commands() == []  # nothing global
    commands = c.tree.get_commands(guild=c.guild)
    assert [cmd.name for cmd in commands] == ["task"]
    task = commands[0]
    assert isinstance(task, discord.app_commands.Command)
    assert task.guild_only is True
    assert task.allowed_installs is not None
    assert task.allowed_installs.guild and not task.allowed_installs.user
    assert task.allowed_contexts is not None
    assert task.allowed_contexts.guild
    assert not task.allowed_contexts.dm_channel and not task.allowed_contexts.private_channel
    assert task.default_permissions is not None and task.default_permissions.administrator
    assert "PUBLIC" in task.description


def test_the_options_have_the_limits_of_proof_check_input() -> None:
    from dispatch import proof

    c = client()
    task = c.tree.get_commands(guild=c.guild)[0]
    assert isinstance(task, discord.app_commands.Command)
    options = {p.name: p for p in task.parameters}
    assert (options["title"].min_value, options["title"].max_value) == (1, proof.MAX_TITLE)
    assert options["details"].max_value == proof.MAX_DETAILS
    assert options["title"].required and not options["details"].required
    assert not options["files"].required


def test_the_bot_leaves_any_other_server_and_keeps_its_own() -> None:
    c = client()
    left: list[int] = []

    class Guild(SimpleNamespace):
        async def leave(self) -> None:
            left.append(self.id)

    asyncio.run(c.on_guild_join(cast(Any, Guild(id=999))))
    asyncio.run(c.on_guild_join(cast(Any, Guild(id=SETTINGS.guild_id))))
    assert left == [999]
