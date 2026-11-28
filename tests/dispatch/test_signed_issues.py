"""The dispatcher accepts an issue the Discord bot opened only with a valid owner
signature, for the claude route only (ADR-042 decision 8). Nothing here touches the
real /etc files or the network."""

from dataclasses import replace
from datetime import datetime
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dispatch import __main__ as cli
from dispatch import brief, classify, github, local, proof, state
from dispatch.config import load_settings
from dispatch.github import Issue
from tests.dispatch.helpers import (
    BOT,
    OWNER,
    FakeGitHub,
    issue_json,
    labeled,
    make_settings,
    write_env,
)
from tests.dispatch.test_local_step import FakeWorker, FakeWriter

KEY = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
OWNER_NUMBER = "123456789012345678"
TRUST = proof.Trust(BOT, KEY.public_key(), OWNER_NUMBER)
TITLE = "Fix the flaky test"
TEXT = "Make the probe longer.\n\nFiles:\n- tests/test_memory_api.py"


def signed_issue(number: int = 228, **over: object) -> Issue:
    fields: dict[str, object] = {
        "author": BOT,
        "title": TITLE,
        "labels": (github.AUTO_LABEL, "dispatch:claude-only"),
    }
    subject = proof.Subject(number, str(over.pop("signed_title", TITLE)), TEXT)
    body = proof.sign_body(KEY, subject, OWNER_NUMBER, ts=int(datetime.now().timestamp()))
    fields.update({"body": body, "number": number, **over})
    return Issue(**fields)  # type: ignore[arg-type]


def trust(issue: Issue, tmp_path: Path, signature: object = TRUST) -> github.TrustCheck:
    settings = make_settings(tmp_path)
    fake = FakeGitHub(issues=[])
    with fake.client(settings) as gh:
        result = github.check_trust(gh, settings, issue, signature)  # type: ignore[arg-type]
    assert fake.requests == []  # a signature needs no timeline: nothing to ask GitHub
    return result


def test_a_valid_signature_counts_as_the_owners(tmp_path: Path) -> None:
    result = trust(signed_issue(), tmp_path)
    assert result == github.TrustCheck(True, "signed by the owner's bot (claude route only)", True)


def test_labels_and_who_added_them_do_not_matter(tmp_path: Path) -> None:
    assert trust(signed_issue(labels=()), tmp_path).ok
    assert trust(signed_issue(labels=("dispatch:local-ok",)), tmp_path).ok


@pytest.mark.parametrize(
    "change",
    [
        {"title": TITLE + "!"},
        {"body": "Do something else.\n" + signed_issue().body.rpartition("\n")[2]},
        {"number": 229},
        {"body": signed_issue().body + "\n"},
        {"body": "no proof here"},
        {"body": ""},
        {"author": "mallory"},
    ],
    ids=["title", "body", "number-copy", "trailing", "no-proof", "empty", "stranger"],
)
def test_a_changed_or_unsigned_issue_is_refused(tmp_path: Path, change: dict[str, object]) -> None:
    """Signed for #228, then edited, or copied to another issue number."""
    issue = replace(signed_issue(), **change)  # type: ignore[arg-type]
    if issue.author != BOT:  # a stranger goes down the owner path, which asks GitHub
        settings = make_settings(tmp_path)
        with FakeGitHub(issues=[]).client(settings) as gh:
            result = github.check_trust(gh, settings, issue, TRUST)
    else:
        result = trust(issue, tmp_path)
    assert not result.ok and not result.signed


def test_a_proof_line_on_the_owners_own_issue_changes_nothing(tmp_path: Path) -> None:
    """The owner's issues still need the owner's label events; a proof line adds nothing."""
    settings = make_settings(tmp_path)
    issue = signed_issue(author=OWNER)
    fake = FakeGitHub(issues=[], events={issue.number: [labeled("mallory")]})
    with fake.client(settings) as gh:
        result = github.check_trust(gh, settings, issue, TRUST)
    assert result == github.TrustCheck(False, "dispatch:auto not added by the owner")


def test_a_pull_request_item_is_refused_even_if_it_were_signed(tmp_path: Path) -> None:
    result = trust(replace(signed_issue(), is_pull_request=True), tmp_path)
    assert not result.ok and "pull request" in result.reason


@pytest.mark.parametrize(
    ("owner", "repo"), [("someone", "aether"), ("BoxDelta", "fork"), ("boxdelta", "aether")]
)
def test_the_signature_counts_only_for_this_repository(
    tmp_path: Path, owner: str, repo: str
) -> None:
    settings = load_settings(
        write_env(tmp_path / "other.env", DISPATCH_OWNER=owner, DISPATCH_REPO=repo)
    )
    with FakeGitHub(issues=[]).client(settings) as gh:
        result = github.check_trust(gh, settings, signed_issue(), TRUST)
    assert result == github.TrustCheck(
        False, "bot issue without a valid signature: another repository"
    )


def test_another_key_is_refused(tmp_path: Path) -> None:
    other = proof.Trust(BOT, Ed25519PrivateKey.generate().public_key(), OWNER_NUMBER)
    result = trust(signed_issue(), tmp_path, other)
    assert not result.ok and "signature does not match" in result.reason


def test_another_owner_id_is_refused(tmp_path: Path) -> None:
    other = proof.Trust(BOT, KEY.public_key(), "999")
    assert not trust(signed_issue(), tmp_path, other).ok


def test_missing_key_files_are_a_reason_not_an_exception(tmp_path: Path) -> None:
    result = trust(signed_issue(), tmp_path, "public key: the file is missing")
    assert result == github.TrustCheck(
        False, "bot issue without a valid signature: public key: the file is missing"
    )


def test_the_default_loader_reads_the_fixed_files_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(proof, "load_public_key", lambda: KEY.public_key())
    monkeypatch.setattr(proof, "load_owner_id", lambda: OWNER_NUMBER)
    assert github.signature_trust(settings) == TRUST

    monkeypatch.setattr(proof, "load_owner_id", lambda: None)
    assert github.signature_trust(settings) == "the owner id file is missing or not trusted"

    monkeypatch.setattr(proof, "load_public_key", lambda: "public key: the file is missing")
    assert github.signature_trust(settings) == "public key: the file is missing"


def test_without_the_files_a_bot_issue_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(proof, "load_public_key", lambda: "public key: the file is missing")
    settings = make_settings(tmp_path)
    fake = FakeGitHub(issues=[])
    with fake.client(settings) as gh:
        assert not github.check_trust(gh, settings, signed_issue()).ok


# --- sorting: the claude route only ----------------------------------------------------


def _bot_item(issue: Issue) -> dict[str, object]:
    return issue_json(
        issue.number, author=BOT, labels=issue.labels, title=issue.title, body=issue.body
    )


def test_a_signed_issue_goes_to_claude_without_a_model_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(github, "signature_trust", lambda _settings: TRUST)
    issue = signed_issue(labels=(github.AUTO_LABEL, github.LOCAL_OK_LABEL))
    fake = FakeGitHub(
        issues=[_bot_item(issue)],
        events={issue.number: [labeled(BOT), labeled(BOT, github.LOCAL_OK_LABEL)]},
    )

    def never(_: Issue) -> classify.Decision:
        raise AssertionError("a signed issue must not reach the model")

    with fake.client(settings) as gh:
        out = cli.sort_issues(gh, settings, never, None)

    assert [(s.row.issue, s.row.route, s.row.step) for s in out] == [(228, "claude", "label")]
    assert "signed by the owner's bot" in out[0].row.reason


def test_an_unsigned_bot_issue_is_refused_at_trust(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(github, "signature_trust", lambda _settings: TRUST)
    item = issue_json(7, author=BOT, body="Do this.", labels=(github.AUTO_LABEL,))
    fake = FakeGitHub(issues=[item], events={7: [labeled(BOT)]})
    with fake.client(settings) as gh:
        out = cli.sort_issues(gh, settings, lambda _: pytest.fail("no model"), None)
    assert out[0].row.step == "trust" and out[0].issue is None


def test_the_brief_is_built_from_the_verified_issue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sorted item carries the very issue object that was verified."""
    settings = make_settings(tmp_path)
    monkeypatch.setattr(github, "signature_trust", lambda _settings: TRUST)
    issue = signed_issue()
    fake = FakeGitHub(issues=[_bot_item(issue)])
    with fake.client(settings) as gh:
        out = cli.sort_issues(gh, settings, lambda _: pytest.fail("no model"), None)
    assert out[0].issue is not None
    assert (out[0].issue.title, out[0].issue.body) == (issue.title, issue.body)


def test_a_signed_issue_never_goes_local(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Even if one reached the local list, the local step skips it (ADR-042 decision 5)."""
    settings = make_settings(tmp_path)
    monkeypatch.setattr(github, "signature_trust", lambda _settings: TRUST)
    issue = signed_issue()
    fake = FakeGitHub(issues=[_bot_item(issue)])
    writer = FakeWriter()
    worker = FakeWorker([local.Outcome("opened", "1 files")])
    run = cli.BriefRun(
        settings,
        datetime(2026, 11, 28, 12, 0),
        brief.load_template(),
        tmp_path / "s.json",
        tmp_path / "b",
    )
    step = cli.LocalStep(
        fake.client(settings),
        github.make_write_client(settings, httpx.MockTransport(writer.handler)),
        lambda _issue: "notes",
        run,
        worker,
    )
    st = state.State(local={issue.number})

    rows = step.process(st, {issue.number: issue})

    assert rows == [] and worker.tried == [] and writer.calls() == []
    assert st.local == {issue.number}
