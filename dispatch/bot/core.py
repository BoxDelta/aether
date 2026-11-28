"""The bot's decisions (ADR-042 decisions 4, 5, 6, 11), independent of Discord.

``Bot.handle`` takes what Discord reported about a ``/task`` (numeric IDs set by Discord, the
options the owner typed) and returns what to say to the owner, or ``None`` to say nothing.
It never repeats task text in a reply, a log line or an error.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from dispatch import proof
from dispatch.bot import state as bot_state
from dispatch.bot.config import BotSettings
from dispatch.bot.github import BotGitHub, BotGitHubError

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

log = logging.getLogger("aether.bot")


@dataclass(frozen=True)
class Request:
    """A ``/task``, as Discord delivered it. The IDs come from Discord, never from the text."""

    guild_id: int | None
    channel_id: int | None
    user_id: int
    user_is_bot: bool
    interaction_id: int
    title: str
    details: str
    files: tuple[str, ...] = ()


@dataclass(frozen=True)
class Reply:
    """Shown only to the owner (ephemeral). Fixed texts: nothing the owner typed comes back."""

    text: str


class Bot:
    def __init__(
        self,
        settings: BotSettings,
        signing_key: Ed25519PrivateKey,
        github: BotGitHub,
        state_file: Path = bot_state.STATE_FILE,
        clock: Callable[[], float] = bot_state.now,
    ) -> None:
        self._settings, self._key, self._github = settings, signing_key, github
        self._state_file, self._clock = state_file, clock
        self._lock = threading.Lock()  # one task at a time: state is read, checked and saved

    def allowed(self, request: Request) -> bool:
        """The numeric checks of ADR-042 decision 4. No names are compared."""
        settings = self._settings
        return (
            request.guild_id == settings.guild_id
            and request.channel_id == settings.channel_id
            and request.user_id == settings.owner_id
            and not request.user_is_bot
        )

    def handle(self, request: Request) -> Reply | None:
        if not self.allowed(request):
            return None  # silently: no reply, nothing logged about the text or the person
        with self._lock:
            return self._handle_allowed(request)

    def _handle_allowed(self, request: Request) -> Reply | None:
        try:
            state = bot_state.load(self._state_file)
        except bot_state.BotStateError:
            log.error("task refused: the state file is unreadable")
            return Reply("The bot cannot read its own state, so it made nothing.")
        if state.already_served(request.interaction_id):
            return None  # Discord delivered it twice: one issue per interaction
        now = self._clock()
        if state.over_limit(now):
            return Reply(f"Too many tasks: the limit is {bot_state.MAX_PER_HOUR} an hour.")
        refusal = _refusal(request)
        if refusal is not None:
            return Reply(f"Not created: {refusal}.")
        try:
            self._github.check_identity()  # a read, before anything is created
        except BotGitHubError:
            log.error("the GitHub token is not usable as the machine user")
            return Reply("The bot's GitHub token is not the machine user's; nothing was created.")
        state.record(request.interaction_id, now)  # before any call: a crash must not repeat it
        bot_state.save(state, self._state_file)
        return self._create(request, now)

    def _create(self, request: Request, now: float) -> Reply:
        title = proof.normalize_title(request.title)
        text = proof.render_text(request.details, request.files)
        try:
            number = self._github.create_issue(title, text)
        except BotGitHubError:
            log.error("create failed")
            return Reply(
                "GitHub did not confirm the task. An unsigned issue may exist; the dispatcher "
                "skips it. Send the task again."
            )
        subject = proof.Subject(number, title, text)
        body = proof.sign_body(self._key, subject, str(self._settings.owner_id), ts=int(now))
        try:
            self._github.edit_body(number, body)
        except BotGitHubError:
            log.error("sign failed for #%d", number)
            return Reply(
                f"#{number} was created but could not be signed, so the dispatcher will skip it. "
                "Send the task again."
            )
        try:
            self._github.add_labels(number)
        except BotGitHubError:
            log.error("labels failed for #%d", number)
            return Reply(
                f"#{number} is signed but could not be labelled, so the dispatcher will not see "
                "it yet. Send the task again."
            )
        log.info("task accepted: issue #%d", number)
        return Reply(f"#{number} created.")


def _refusal(request: Request) -> str | None:
    """Why the task cannot be made, as a fixed phrase. Never repeats the input."""
    problem = proof.check_input(request.title, request.details, request.files)
    if problem is not None:
        return problem
    if not proof.render_text(request.details, request.files):
        return "give the details or at least one file"
    return None
