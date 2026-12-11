"""What a ``/task`` does between Discord and the bot's core (ADR-042 decisions 3 and 11), kept
free of ``discord.py`` so it is tested everywhere. The Discord layer (``discord_app.py``) only
turns a Discord interaction into an ``Incoming`` and passes in two coroutines to answer with.

A request that fails the numeric checks gets no answer at all, not even "thinking": the
person sees nothing from the bot. The owner's answer is ephemeral and fixed text.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from dispatch.bot.core import Reply, Request

log = logging.getLogger("aether.bot")

MAX_FILES_TEXT = 1200
FAILED = "Something went wrong; the task may not have been made. Nothing you typed was logged."
REPEATED = "That task was already handled."


@dataclass(frozen=True)
class Incoming:
    """A ``/task`` as the Discord layer read it. The IDs come from Discord's interaction."""

    guild_id: int | None
    channel_id: int | None
    user_id: int
    user_is_bot: bool
    interaction_id: int
    title: str
    details: str
    files_text: str


class Handler(Protocol):
    def allowed(self, request: Request) -> bool: ...

    def handle(self, request: Request) -> Reply | None: ...


def parse_files(text: str | None) -> tuple[str, ...]:
    """File names typed as one comma-separated option; blanks dropped. Checked later by
    ``proof.check_input`` (at most 5, no control characters, trimmed)."""
    if not text or len(text) > MAX_FILES_TEXT:
        return ()
    return tuple(part.strip() for part in text.split(",") if part.strip())


def to_request(incoming: Incoming) -> Request:
    return Request(
        guild_id=incoming.guild_id,
        channel_id=incoming.channel_id,
        user_id=incoming.user_id,
        user_is_bot=incoming.user_is_bot,
        interaction_id=incoming.interaction_id,
        title=incoming.title,
        details=incoming.details,
        files=parse_files(incoming.files_text),
    )


async def handle_task(
    bot: Handler,
    incoming: Incoming,
    defer: Callable[[], Awaitable[None]],
    respond: Callable[[str], Awaitable[None]],
) -> None:
    request = to_request(incoming)
    if len(incoming.files_text) > MAX_FILES_TEXT:
        # Too long to even split: refuse without touching the core, still only to the owner.
        if bot.allowed(request):
            await defer()
            await respond("Not created: the file list is too long.")
        return
    if not bot.allowed(request):
        return  # no defer, no reply: the bot stays silent for everyone but the owner
    await defer()  # GitHub calls can take longer than Discord's 3 seconds
    try:
        reply = await asyncio.to_thread(bot.handle, request)
    except Exception as exc:
        log.error("task failed: %s", type(exc).__name__)
        await respond(FAILED)
        return
    await respond(reply.text if reply is not None else REPEATED)
