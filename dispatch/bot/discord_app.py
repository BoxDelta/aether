"""The Discord layer (ADR-042 decisions 1 to 4): the only module that imports ``discord``.

One outbound gateway connection and nothing else: no port is opened. Intents are ``guilds``
only (no members, presence or message content), so the bot cannot read what anyone says in
the channel. The one command, ``/task``, exists only in the owner's server, is hidden from
non-administrators, cannot be used in DMs or installed to a user, and answers only the owner,
only to the owner (ephemeral). The bot leaves any other server it finds itself in.
"""

import logging

import discord
from discord import app_commands

from dispatch.bot import command
from dispatch.bot.config import BotSettings

log = logging.getLogger("aether.bot")

DESCRIPTION = "Make a task for the dispatcher. It becomes a PUBLIC GitHub issue."


class BotClient(discord.Client):
    def __init__(self, settings: BotSettings, handler: command.Handler) -> None:
        intents = discord.Intents.none()
        intents.guilds = True
        super().__init__(
            intents=intents,
            allowed_mentions=discord.AllowedMentions.none(),
            max_messages=None,
        )
        self.settings = settings
        self.guild = discord.Object(id=settings.guild_id)
        self.tree = app_commands.CommandTree(self)
        self._register(handler)

    def _register(self, handler: command.Handler) -> None:
        @self.tree.command(name="task", description=DESCRIPTION, guild=self.guild)
        @app_commands.guild_only()
        @app_commands.allowed_installs(guilds=True, users=False)
        @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
        @app_commands.default_permissions(administrator=True)
        @app_commands.describe(
            title="One line. Public.",
            details="What to do. Public: no personal details, no secrets, no memory data.",
            files="Files to change, comma-separated (at most 5).",
        )
        async def task(
            interaction: discord.Interaction,
            title: app_commands.Range[str, 1, 120],
            details: app_commands.Range[str, 0, 2000] = "",
            files: app_commands.Range[str, 0, command.MAX_FILES_TEXT] = "",
        ) -> None:
            incoming = command.Incoming(
                guild_id=interaction.guild_id,
                channel_id=interaction.channel_id,
                user_id=interaction.user.id,
                user_is_bot=interaction.user.bot,
                interaction_id=interaction.id,
                title=title,
                details=details,
                files_text=files,
            )

            async def defer() -> None:
                await interaction.response.defer(ephemeral=True, thinking=True)

            async def respond(text: str) -> None:
                await interaction.followup.send(
                    text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
                )

            await command.handle_task(handler, incoming, defer, respond)

    async def setup_hook(self) -> None:
        await self.tree.sync(guild=self.guild)

    async def on_ready(self) -> None:
        log.info("ready: in %d server(s)", len(self.guilds))
        for guild in list(self.guilds):
            await self._leave_if_other(guild)

    async def on_guild_join(self, guild: discord.Guild) -> None:
        await self._leave_if_other(guild)

    async def _leave_if_other(self, guild: discord.Guild) -> None:
        if guild.id != self.settings.guild_id:
            log.warning("left a server that is not the configured one")
            await guild.leave()


def run(settings: BotSettings, handler: command.Handler) -> None:
    """Connect and serve until stopped. ``log_handler=None``: logging is set up by the service,
    with the secrets redacted, before this is called."""
    client = BotClient(settings, handler)
    client.run(settings.discord_token, log_handler=None)
