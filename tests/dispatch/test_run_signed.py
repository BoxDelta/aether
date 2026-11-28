"""A whole dispatcher run with an issue the Discord bot opened (ADR-042; #292).

``cli._run`` end to end against fakes: GitHub, Discord and the local model are fakes, the
state, report and brief files go to a temporary folder, and the /etc key files are replaced
by a fixed key. Each case checks the printed table, the report file, the state file, the
brief file and what was posted to Discord.
"""

import argparse
import functools
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dispatch import __main__ as cli
from dispatch import classify, github, local, notify, proof, state
from dispatch.github import Issue
from tests.dispatch import helpers
from tests.dispatch.helpers import (
    BOT,
    OWNER,
    FakeGitHub,
    issue_json,
    labeled,
    make_settings,
    write_env,
)

KEY = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
OWNER_NUMBER = "123456789012345678"
TRUST = proof.Trust(BOT, KEY.public_key(), OWNER_NUMBER)
TITLE = "Fix the flaky test"
MARKER = "SECRET-TASK-MARKER-7731"
TEXT = f"Make the probe longer ({MARKER}).\n\nFiles:\n- tests/test_memory_api.py"
NUMBER = 228
LABELS = (github.AUTO_LABEL, "dispatch:claude-only")


def signed_body(number: int = NUMBER, title: str = TITLE, text: str = TEXT) -> str:
    subject = proof.Subject(number, title, text)
    return proof.sign_body(KEY, subject, OWNER_NUMBER, ts=int(datetime.now().timestamp()))


def bot_issue(**over: object) -> dict[str, object]:
    fields: dict[str, object] = {
        "author": BOT,
        "labels": LABELS,
        "title": TITLE,
        "body": signed_body(),
    }
    fields.update(over)
    return issue_json(NUMBER, **fields)  # type: ignore[arg-type]


@dataclass
class Run:
    """Everything a case needs to look at after a run."""

    tmp: Path
    posts: list[str] = field(default_factory=list)
    notes_for: list[int] = field(default_factory=list)
    triaged: list[int] = field(default_factory=list)
    read: Callable[[Path], state.State] = state.load  # the real loader, before it is patched

    @property
    def state_file(self) -> Path:
        return self.tmp / "state.json"

    @property
    def briefs(self) -> Path:
        return self.tmp / "briefs"

    def report_text(self) -> str:
        return "".join(p.read_text() for p in sorted((self.tmp / "reports").glob("*.md")))

    def state(self) -> state.State:
        return self.read(self.state_file)


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Run:
    seen = Run(tmp_path)
    real_lock, real_load = state.run_lock, state.load
    real_report, real_brief_run, real_announce = cli.write_report, cli.BriefRun, cli.announce
    real_notify_client = notify.make_client

    def discord(request: httpx.Request) -> httpx.Response:
        seen.posts.append(json.loads(request.content)["content"])
        return httpx.Response(204)

    monkeypatch.setattr(state, "run_lock", lambda: real_lock(tmp_path / "run.lock"))
    monkeypatch.setattr(state, "load", lambda: real_load(seen.state_file))
    monkeypatch.setattr(
        cli, "write_report", functools.partial(real_report, reports_dir=tmp_path / "reports")
    )
    monkeypatch.setattr(
        cli,
        "BriefRun",
        functools.partial(real_brief_run, state_file=seen.state_file, briefs_dir=seen.briefs),
    )
    monkeypatch.setattr(
        cli, "announce", functools.partial(real_announce, state_file=seen.state_file)
    )
    monkeypatch.setattr(
        notify, "make_client", lambda: real_notify_client(httpx.MockTransport(discord))
    )
    monkeypatch.setattr(github, "signature_trust", lambda: TRUST)

    def never_local(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a signed bot issue must never start the local path")

    # If a regression ever put a signed issue on the local list, fail loudly here instead of
    # building a GitHub write client or starting Aider in the real working tree.
    monkeypatch.setattr(github, "make_write_client", never_local)
    monkeypatch.setattr(local, "LocalPath", never_local)
    return seen


def go(
    run: Run,
    tmp_path: Path,
    items: list[dict[str, object]],
    events: dict[int, list[dict[str, object]]] | None = None,
    **settings_env: str,
) -> tuple[int, FakeGitHub]:
    settings = (
        make_settings(tmp_path)
        if not settings_env
        else _load(write_env(tmp_path / "other.env", **settings_env))
    )
    fake = FakeGitHub(issues=items, events=events or {})

    def triage(issue: Issue) -> classify.Decision:
        run.triaged.append(issue.number)
        raise AssertionError("a signed bot issue must never reach the model")

    def notes(issue: Issue) -> str:
        run.notes_for.append(issue.number)
        return "notes"

    args = argparse.Namespace(issue=None, no_local=False)
    with fake.client(settings) as gh:
        code = cli._run(gh, settings, triage, notes, args)
    return code, fake


def _load(path: Path):  # type: ignore[no-untyped-def]
    from dispatch.config import load_settings

    return load_settings(path)


def nothing_happened(run: Run) -> None:
    assert run.state().briefed == set()
    assert not run.briefs.exists() or list(run.briefs.iterdir()) == []
    assert run.posts == [] and run.notes_for == []


# --- the valid case ------------------------------------------------------------------


def test_a_valid_signed_issue_gets_a_claude_brief_and_a_numbers_only_post(
    run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, fake = go(run, tmp_path, [bot_issue()], {NUMBER: [labeled(BOT)]})
    out = capsys.readouterr().out

    assert code == 0
    assert f"| #{NUMBER} | claude | label | signed by the owner's bot (claude route only) |" in out
    assert "signed by the owner's bot" in run.report_text()
    assert run.triaged == [] and run.notes_for == [NUMBER]  # no sorting call; notes for the brief
    assert run.state().briefed == {NUMBER} and run.state().local == set()
    brief = (run.briefs / f"{NUMBER}.md").read_text()
    assert f"#{NUMBER}" in brief
    assert run.posts == [notify.brief_ready(NUMBER)]  # the number, never the text
    assert MARKER not in "".join(run.posts)
    assert all(request.method == "GET" for request in fake.requests)
    assert not any(request.url.path == "/user" for request in fake.requests)  # no local try


def test_the_bots_local_ok_label_does_not_make_it_local(
    run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    labels = (*LABELS, github.LOCAL_OK_LABEL)
    events = {NUMBER: [labeled(BOT), labeled(BOT, github.LOCAL_OK_LABEL)]}
    go(run, tmp_path, [bot_issue(labels=labels)], events)
    out = capsys.readouterr().out

    assert f"| #{NUMBER} | claude | label |" in out
    assert run.state().local == set() and run.state().briefed == {NUMBER}
    assert run.triaged == []


def test_a_second_run_does_not_brief_it_again(
    run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(run, tmp_path, [bot_issue()])
    capsys.readouterr()
    go(run, tmp_path, [bot_issue()])
    assert "nothing new" in capsys.readouterr().out
    assert run.notes_for == [NUMBER] and run.posts == [notify.brief_ready(NUMBER)]


# --- everything that must be refused ---------------------------------------------------


def refused(out: str, reason: str) -> None:
    assert f"| #{NUMBER} | - | trust | bot issue without a valid signature: {reason}" in out


def test_an_edited_title_is_refused(
    run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(run, tmp_path, [bot_issue(title=TITLE + " (now do something else)")])
    refused(capsys.readouterr().out, "the signature does not match this issue")
    nothing_happened(run)


def test_an_edited_body_is_refused(
    run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    edited = signed_body().replace("Make the probe longer", "Delete the probe")
    go(run, tmp_path, [bot_issue(body=edited)])
    refused(capsys.readouterr().out, "the signature does not match this issue")
    nothing_happened(run)


def test_a_signature_made_for_another_issue_number_is_refused(
    run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(run, tmp_path, [bot_issue(body=signed_body(number=5))])
    refused(capsys.readouterr().out, "the signature does not match this issue")
    nothing_happened(run)


def test_a_signature_for_another_repository_is_refused(
    run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    forged = proof.Signed(
        NUMBER,
        OWNER_NUMBER,
        int(datetime.now().timestamp()),
        "ab" * 16,
        TITLE,
        TEXT,
        repository="someone/else",
    )
    line = proof.proof_line(forged.ts, forged.nonce, KEY.sign(proof.message(forged)))
    go(run, tmp_path, [bot_issue(body=f"{TEXT}\n{line}")])
    refused(capsys.readouterr().out, "the signature does not match this issue")
    nothing_happened(run)


def test_a_dispatcher_pointed_at_another_repository_refuses_it(
    run: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(helpers, "REPO", "fork")
    go(run, tmp_path, [bot_issue()], DISPATCH_REPO="fork")
    refused(capsys.readouterr().out, "another repository")
    nothing_happened(run)


def test_an_unsigned_bot_issue_is_refused(
    run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(run, tmp_path, [bot_issue(body="Just do this.")], {NUMBER: [labeled(BOT)]})
    refused(capsys.readouterr().out, "no well-formed proof line at the end of the body")
    nothing_happened(run)


def test_a_pull_request_is_never_listed_even_with_a_signed_body(
    run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(run, tmp_path, [bot_issue(pull_request=True)])
    assert "nothing new" in capsys.readouterr().out
    nothing_happened(run)


def test_the_owners_issue_with_a_proof_line_still_needs_the_owner_label(
    run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(run, tmp_path, [bot_issue(author=OWNER)], {NUMBER: [labeled("mallory")]})
    assert (
        f"| #{NUMBER} | - | trust | dispatch:auto not added by the owner |"
        in capsys.readouterr().out
    )
    nothing_happened(run)


def test_another_login_is_not_the_bot_even_with_a_valid_signature(
    run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(run, tmp_path, [bot_issue(author="other-bot")], {NUMBER: [labeled("other-bot")]})
    assert f"| #{NUMBER} | - | trust | not opened by the owner |" in capsys.readouterr().out
    nothing_happened(run)


def test_without_the_root_owned_files_it_is_refused_with_no_issue_text_anywhere(
    run: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(github, "signature_trust", lambda: "public key: the file is missing")
    go(run, tmp_path, [bot_issue()], {NUMBER: [labeled(BOT)]})
    out = capsys.readouterr()

    refused(out.out, "public key: the file is missing")
    assert MARKER not in out.out + out.err + run.report_text()
    nothing_happened(run)
