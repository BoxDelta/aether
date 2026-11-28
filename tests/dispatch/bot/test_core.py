"""The bot's decisions (ADR-042): who is accepted, the signing flow, what is never said."""

import json
import logging
import threading
from dataclasses import dataclass, field, replace
from pathlib import Path

import httpx
import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dispatch import proof
from dispatch.bot import core, state
from dispatch.bot.config import BotSettings
from dispatch.bot.github import BotGitHub

KEY = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
OWNER_ID, GUILD, CHANNEL = 111111111111111111, 222222222222222222, 333333333333333333
SETTINGS = BotSettings(OWNER_ID, GUILD, CHANNEL, "fake-discord-token-1", "fake-github-token-2")
MARKER = "SECRET-TASK-MARKER-5512"
NOW = 1_795_900_000.0


@dataclass
class FakeGitHub:
    """Answers the three calls the bot may make; records them."""

    next_number: int = 228
    fail_at: str | None = None
    login: str = proof.BOT_LOGIN
    calls: list[tuple[str, str, dict[str, object]]] = field(default_factory=list)
    reads: int = 0  # GET /user: whose token is this

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/user":
            self.reads += 1
            return httpx.Response(200, json={"login": self.login})
        payload = json.loads(request.content)
        self.calls.append((request.method, request.url.path, payload))
        if self.fail_at == request.method + request.url.path.rsplit("/", 1)[-1]:
            return httpx.Response(500, json={"message": "boom"})
        if request.method == "POST" and request.url.path.endswith("/issues"):
            number = self.next_number
            self.next_number += 1
            return httpx.Response(201, json={"number": number, "user": {"login": self.login}})
        return httpx.Response(200, json={})


def make_bot(tmp_path: Path, fake: FakeGitHub | None = None) -> tuple[core.Bot, FakeGitHub, Path]:
    fake = fake or FakeGitHub()
    github = BotGitHub("fake-github-token-2", httpx.MockTransport(fake.handler))
    path = tmp_path / "state.json"
    return core.Bot(SETTINGS, KEY, github, path, lambda: NOW), fake, path


def request(**over: object) -> core.Request:
    base = core.Request(
        guild_id=GUILD,
        channel_id=CHANNEL,
        user_id=OWNER_ID,
        user_is_bot=False,
        interaction_id=1,
        title="Fix the flaky test",
        details=f"Make the probe longer ({MARKER}).",
        files=("tests/test_memory_api.py",),
    )
    return replace(base, **over)  # type: ignore[arg-type]


# --- who is accepted ---------------------------------------------------------------


def test_the_owner_in_the_right_place_is_served(tmp_path: Path) -> None:
    bot, fake, _ = make_bot(tmp_path)
    reply = bot.handle(request())
    assert reply == core.Reply("#228 created.")
    assert [(m, p.rsplit("/", 1)[-1]) for m, p, _ in fake.calls] == [
        ("POST", "issues"),
        ("PATCH", "228"),
        ("POST", "labels"),
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"user_id": OWNER_ID + 1},
        {"user_id": 0},
        {"guild_id": GUILD + 1},
        {"guild_id": None},  # a DM
        {"channel_id": CHANNEL + 1},
        {"channel_id": None},
        {"user_is_bot": True},
    ],
    ids=["stranger", "zero", "other-server", "dm", "other-channel", "no-channel", "bot-user"],
)
def test_everyone_else_is_ignored_silently(tmp_path: Path, change: dict[str, object]) -> None:
    bot, fake, path = make_bot(tmp_path)
    assert bot.handle(request(**change)) is None
    assert fake.calls == []
    assert not path.exists()  # not even the state is touched


def test_a_stranger_leaves_nothing_in_the_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    bot, _, _ = make_bot(tmp_path)
    with caplog.at_level(logging.DEBUG):
        bot.handle(request(user_id=999, details=MARKER))
    assert caplog.records == []


# --- the signing flow ---------------------------------------------------------------


def test_the_issue_is_created_unsigned_then_signed_once_then_labelled(tmp_path: Path) -> None:
    bot, fake, _ = make_bot(tmp_path)
    bot.handle(request())
    (create, edit, labels) = fake.calls

    title = "Fix the flaky test"
    text = proof.render_text(f"Make the probe longer ({MARKER}).", ("tests/test_memory_api.py",))
    assert create == ("POST", "/repos/BoxDelta/aether/issues", {"title": title, "body": text})
    assert "aether-proof" not in str(
        create[2]["body"]
    )  # nothing signed yet: the dispatcher skips it

    body = str(edit[2]["body"])
    assert edit[0:2] == ("PATCH", "/repos/BoxDelta/aether/issues/228") and set(edit[2]) == {"body"}
    parts = proof.split_body(body)
    assert parts is not None and parts[0] == text
    result = proof.verify(
        proof.IssueView(228, title, body, proof.BOT_LOGIN, False),
        proof.Trust(proof.BOT_LOGIN, KEY.public_key(), str(OWNER_ID)),
        now=NOW + 5,
    )
    assert result.ok, result.reason

    assert labels == (
        "POST",
        "/repos/BoxDelta/aether/issues/228/labels",
        {"labels": ["dispatch:auto", "dispatch:claude-only"]},
    )


def test_the_title_is_signed_trimmed(tmp_path: Path) -> None:
    bot, fake, _ = make_bot(tmp_path)
    bot.handle(request(title="  Fix the flaky test  "))
    assert fake.calls[0][2]["title"] == "Fix the flaky test"
    body = str(fake.calls[1][2]["body"])
    result = proof.verify(
        proof.IssueView(228, "Fix the flaky test", body, proof.BOT_LOGIN, False),
        proof.Trust(proof.BOT_LOGIN, KEY.public_key(), str(OWNER_ID)),
        now=NOW,
    )
    assert result.ok


def test_the_signature_is_bound_to_the_claude_route_and_this_repository(tmp_path: Path) -> None:
    """Rebuild the message the bot signed: the right route and repository verify, others do not."""
    bot, fake, _ = make_bot(tmp_path)
    bot.handle(request())
    body = str(fake.calls[1][2]["body"])
    parts = proof.split_body(body)
    assert parts is not None
    text, ts, nonce, signature = parts
    public = KEY.public_key()

    def message(**over: object) -> bytes:
        fields = {
            "number": 228,
            "owner_id": str(OWNER_ID),
            "ts": ts,
            "nonce": nonce,
            "title": "Fix the flaky test",
            "text": text,
            **over,
        }
        return proof.message(proof.Signed(**fields))  # type: ignore[arg-type]

    public.verify(signature, message())  # raises if the bot signed anything else
    for wrong in ({"route": "local"}, {"repository": "someone/else"}, {"owner_id": "1"}):
        with pytest.raises(InvalidSignature):
            public.verify(signature, message(**wrong))


def test_a_proof_for_another_issue_number_would_not_verify(tmp_path: Path) -> None:
    bot, fake, _ = make_bot(tmp_path, FakeGitHub(next_number=300))
    bot.handle(request())
    body = str(fake.calls[1][2]["body"])
    trust = proof.Trust(proof.BOT_LOGIN, KEY.public_key(), str(OWNER_ID))
    good = proof.IssueView(300, "Fix the flaky test", body, proof.BOT_LOGIN, False)
    copied = proof.IssueView(301, "Fix the flaky test", body, proof.BOT_LOGIN, False)
    assert proof.verify(good, trust, now=NOW).ok and not proof.verify(copied, trust, now=NOW).ok


# --- failures: fixed replies, nothing repeated ------------------------------------------


@pytest.mark.parametrize(
    ("fail_at", "needle", "calls"),
    [
        ("POSTissues", "did not confirm the task", 1),
        ("PATCH228", "created but could not be signed", 2),
        ("POSTlabels", "could not be labelled", 3),
    ],
)
def test_a_failed_step_gets_a_fixed_reply(
    tmp_path: Path, fail_at: str, needle: str, calls: int, caplog: pytest.LogCaptureFixture
) -> None:
    bot, fake, _ = make_bot(tmp_path, FakeGitHub(fail_at=fail_at))
    with caplog.at_level(logging.DEBUG):
        reply = bot.handle(request())
    assert reply is not None and needle in reply.text
    assert len(fake.calls) == calls
    assert MARKER not in reply.text and MARKER not in caplog.text
    assert "boom" not in reply.text + caplog.text  # GitHub's message is not passed on


def test_a_token_that_is_not_the_machine_user_is_found_before_anything_is_created(
    tmp_path: Path,
) -> None:
    bot, fake, path = make_bot(tmp_path, FakeGitHub(login="BoxDelta"))
    reply = bot.handle(request())
    assert reply is not None and "not the machine user's; nothing was created" in reply.text
    assert fake.reads == 1 and fake.calls == []  # one read, no create, no edit, no labels
    assert not path.exists()  # and the task was not counted


def test_the_token_is_checked_once_per_run(tmp_path: Path) -> None:
    bot, fake, _ = make_bot(tmp_path)
    bot.handle(request(interaction_id=1))
    bot.handle(request(interaction_id=2))
    assert fake.reads == 1


def test_two_threads_with_the_same_interaction_make_one_issue(tmp_path: Path) -> None:
    bot, fake, _ = make_bot(tmp_path)
    results: list[object] = []

    def work() -> None:
        results.append(bot.handle(request(interaction_id=9)))

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sum(r is not None for r in results) == 1
    assert len(fake.calls) == 3


def test_ids_of_the_wrong_type_are_refused(tmp_path: Path) -> None:
    bot, fake, _ = make_bot(tmp_path)
    for change in (
        {"user_id": str(OWNER_ID)},
        {"guild_id": str(GUILD)},
        {"channel_id": float(CHANNEL)},
        {"user_id": True},
    ):
        assert bot.handle(request(**change)) is None
    assert fake.calls == [] and fake.reads == 0


# --- refusing the input ---------------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"title": ""},
        {"title": "x" * 200},
        {"details": "d" * 5000},
        {"files": ("a",) * 6},
        {"title": "x <!-- y"},
        {"details": "see aether-proof v2"},
        {"details": "end --> here"},
        {"details": "a\r\nb"},
        {"details": "bad ‮ text"},
        {"details": "", "files": ()},  # nothing to do
        {"details": "  ", "files": ()},
    ],
    ids=[
        "empty-title",
        "long-title",
        "long-details",
        "six-files",
        "comment-open",
        "proof-word",
        "comment-close",
        "carriage-return",
        "bidi",
        "nothing",
        "blank",
    ],
)
def test_bad_input_is_refused_before_anything_is_made(
    tmp_path: Path, change: dict[str, object]
) -> None:
    bot, fake, path = make_bot(tmp_path)
    reply = bot.handle(request(**change))
    assert reply is not None and reply.text.startswith("Not created:")
    assert fake.calls == []
    assert state.load(path).issued == []  # a refused task does not count against the limit


def test_a_refusal_never_repeats_the_text(tmp_path: Path) -> None:
    bot, _, _ = make_bot(tmp_path)
    reply = bot.handle(request(details=f"{MARKER} <!-- sneaky"))
    assert reply is not None and MARKER not in reply.text and "sneaky" not in reply.text


# --- limits and repeats ---------------------------------------------------------------


def test_the_sixth_task_in_an_hour_is_refused(tmp_path: Path) -> None:
    bot, fake, _ = make_bot(tmp_path)
    for i in range(5):
        assert bot.handle(request(interaction_id=i + 1)) == core.Reply(f"#{228 + i} created.")
    reply = bot.handle(request(interaction_id=99))
    assert reply is not None and "limit is 5 an hour" in reply.text
    assert len(fake.calls) == 15  # five tasks, three calls each, nothing more


def test_the_limit_resets_after_an_hour(tmp_path: Path) -> None:
    clock = [NOW]
    fake = FakeGitHub()
    github = BotGitHub("fake-github-token-2", httpx.MockTransport(fake.handler))
    bot = core.Bot(SETTINGS, KEY, github, tmp_path / "s.json", lambda: clock[0])
    for i in range(5):
        bot.handle(request(interaction_id=i + 1))
    clock[0] += 3601
    assert bot.handle(request(interaction_id=50)) == core.Reply("#233 created.")


def test_the_same_interaction_makes_one_issue(tmp_path: Path) -> None:
    bot, fake, _ = make_bot(tmp_path)
    assert bot.handle(request(interaction_id=7)) is not None
    assert bot.handle(request(interaction_id=7)) is None
    assert len(fake.calls) == 3


def test_a_restart_remembers_the_interactions(tmp_path: Path) -> None:
    first, _, path = make_bot(tmp_path)
    first.handle(request(interaction_id=7))
    second, fake2, _ = make_bot(tmp_path)  # a new process, the same state file
    assert second.handle(request(interaction_id=7)) is None
    assert fake2.calls == [] and path.exists()


def test_an_unreadable_state_file_makes_nothing(tmp_path: Path) -> None:
    bot, fake, path = make_bot(tmp_path)
    path.write_text("not json")
    reply = bot.handle(request())
    assert reply is not None and "cannot read its own state" in reply.text
    assert fake.calls == []


def test_the_task_is_recorded_before_any_call_is_made(tmp_path: Path) -> None:
    """A crash mid-flow must not let the same interaction run again."""
    bot, _, path = make_bot(tmp_path, FakeGitHub(fail_at="POSTissues"))
    bot.handle(request(interaction_id=42))
    assert state.load(path).already_served(42)
    assert bot.handle(request(interaction_id=42)) is None
