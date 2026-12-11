"""The `/task` glue between Discord and the core, with no Discord library (ADR-042)."""

import asyncio
import threading

import pytest

from dispatch.bot import command
from dispatch.bot.core import Reply, Request

OWNER, GUILD, CHANNEL = 111111111111111111, 222222222222222222, 333333333333333333


DEFAULT_REPLY = Reply("#7 created.")


class FakeBot:
    def __init__(self, reply: Reply | None = DEFAULT_REPLY, boom: bool = False) -> None:
        self.reply, self.boom = reply, boom
        self.handled: list[Request] = []
        self.thread: str | None = None

    def allowed(self, request: Request) -> bool:
        return (request.guild_id, request.channel_id, request.user_id) == (GUILD, CHANNEL, OWNER)

    def handle(self, request: Request) -> Reply | None:
        self.thread = threading.current_thread().name
        self.handled.append(request)
        if self.boom:
            raise RuntimeError("SECRET-TASK-TEXT leaked in an error")
        return self.reply


def incoming(**over: object) -> command.Incoming:
    base = command.Incoming(
        guild_id=GUILD,
        channel_id=CHANNEL,
        user_id=OWNER,
        user_is_bot=False,
        interaction_id=5,
        title="A title",
        details="Some details",
        files_text="a.py, b/c.py ,, ",
    )
    return base.__class__(**{**base.__dict__, **over})


def run(bot: FakeBot, task: command.Incoming) -> tuple[list[str], list[str]]:
    events: list[str] = []
    sent: list[str] = []

    async def defer() -> None:
        events.append("defer")

    async def respond(text: str) -> None:
        events.append("respond")
        sent.append(text)

    asyncio.run(command.handle_task(bot, task, defer, respond))
    return events, sent


@pytest.mark.parametrize(
    ("text", "files"),
    [
        (None, ()),
        ("", ()),
        ("a.py", ("a.py",)),
        ("a.py, b/c.py ,, ", ("a.py", "b/c.py")),
        (" , ,", ()),
        ("x" * (command.MAX_FILES_TEXT + 1), ()),
    ],
)
def test_the_file_option_is_split_on_commas(text: str | None, files: tuple[str, ...]) -> None:
    assert command.parse_files(text) == files


def test_the_request_carries_discords_ids_and_the_split_files() -> None:
    request = command.to_request(incoming())
    assert (request.guild_id, request.channel_id, request.user_id) == (GUILD, CHANNEL, OWNER)
    assert request.interaction_id == 5 and request.files == ("a.py", "b/c.py")
    assert (request.title, request.details) == ("A title", "Some details")


def test_the_owner_gets_one_deferred_ephemeral_answer() -> None:
    bot = FakeBot()
    events, sent = run(bot, incoming())
    assert events == ["defer", "respond"] and sent == ["#7 created."]
    assert len(bot.handled) == 1


def test_the_core_runs_off_the_event_loop_thread() -> None:
    bot = FakeBot()
    run(bot, incoming())
    assert bot.thread is not None and bot.thread != threading.current_thread().name


@pytest.mark.parametrize(
    "change",
    [
        {"user_id": OWNER + 1},
        {"guild_id": GUILD + 1},
        {"guild_id": None},
        {"channel_id": CHANNEL + 1},
    ],
    ids=["stranger", "other-server", "dm", "other-channel"],
)
def test_anyone_else_gets_no_answer_at_all(change: dict[str, object]) -> None:
    bot = FakeBot()
    events, sent = run(bot, incoming(**change))
    assert events == [] and sent == [] and bot.handled == []  # not even a "thinking" bubble


def test_a_repeated_interaction_is_told_so_not_left_spinning() -> None:
    events, sent = run(FakeBot(reply=None), incoming())
    assert events == ["defer", "respond"] and sent == [command.REPEATED]


def test_a_crash_gives_a_fixed_reply_without_the_text(caplog: pytest.LogCaptureFixture) -> None:
    bot = FakeBot(boom=True)
    with caplog.at_level("DEBUG"):
        events, sent = run(bot, incoming())
    assert events == ["defer", "respond"] and sent == [command.FAILED]
    assert "SECRET" not in caplog.text and "RuntimeError" in caplog.text


def test_a_file_list_that_is_too_long_is_refused_only_for_the_owner() -> None:
    long = "f," * command.MAX_FILES_TEXT
    bot = FakeBot()
    events, sent = run(bot, incoming(files_text=long))
    assert events == ["defer", "respond"] and "too long" in sent[0] and bot.handled == []

    events, sent = run(bot, incoming(files_text=long, user_id=OWNER + 1))
    assert events == [] and sent == []
