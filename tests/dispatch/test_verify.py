"""``python -m dispatch verify <n>`` (ADR-042 decision 9): the check /work-on runs on an issue
the Discord bot opened. Fakes only: no network, no real /etc files."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dispatch import __main__ as cli
from dispatch import proof, verify

KEY = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
OWNER_NUMBER = "123456789012345678"
TRUST = proof.Trust(proof.BOT_LOGIN, KEY.public_key(), OWNER_NUMBER)
TITLE = "Fix the flaky test"
TEXT = "Make the probe longer.\n\nFiles:\n- tests/test_memory_api.py"
NUMBER = 228


def body(number: int = NUMBER, title: str = TITLE, text: str = TEXT) -> str:
    return proof.sign_body(
        KEY, proof.Subject(number, title, text), OWNER_NUMBER, ts=int(datetime.now().timestamp())
    )


def issue_json(**over: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "number": NUMBER,
        "title": TITLE,
        "body": body(),
        "user": {"login": proof.BOT_LOGIN},
    }
    item.update(over)
    return item


class Github:
    def __init__(self, response: httpx.Response | None = None, **over: Any) -> None:
        self.requests: list[httpx.Request] = []
        self.response = response or httpx.Response(200, json=issue_json(**over))

    def client(self) -> httpx.Client:
        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return self.response

        return verify.make_client(httpx.MockTransport(handler))


def run(github: Github, capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    with github.client() as client:
        code = verify.run_cli(NUMBER, client=client, trust=TRUST)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_a_valid_issue_prints_the_verified_title_and_text(
    capsys: pytest.CaptureFixture[str],
) -> None:
    github = Github()
    code, out, err = run(github, capsys)

    assert code == 0 and err == ""
    assert json.loads(out) == {
        "verified": True,
        "number": NUMBER,
        "author": proof.BOT_LOGIN,
        "route": "claude",
        "title": TITLE,
        "text": TEXT,
    }
    assert len(out.strip().splitlines()) == 1


def test_it_asks_github_once_for_this_repository_with_no_token(
    capsys: pytest.CaptureFixture[str],
) -> None:
    github = Github()
    run(github, capsys)

    (request,) = github.requests
    assert request.method == "GET"
    assert str(request.url) == f"https://api.github.com/repos/{proof.REPOSITORY}/issues/{NUMBER}"
    assert "authorization" not in {name.lower() for name in request.headers}


@pytest.mark.parametrize(
    "change",
    [
        {"title": TITLE + "!"},
        {"body": "Do something else.\n" + body().rpartition("\n")[2]},
        {"body": body(title="A different title")},
        {"body": body() + "\n"},
        {"body": "Just a task, no proof."},
        {"body": None},
        {"body": ""},
        {"user": {"login": "BoxDelta"}},
        {"user": {"login": "mallory"}},
        {"user": None},
        {"pull_request": {"url": "x"}},
    ],
    ids=[
        "title",
        "text",
        "signed-title-differs",
        "trailing-newline",
        "unsigned",
        "null-body",
        "empty-body",
        "owner-author",
        "stranger",
        "no-user",
        "pull-request",
    ],
)
def test_anything_not_validly_signed_is_refused(
    capsys: pytest.CaptureFixture[str], change: dict[str, Any]
) -> None:
    code, out, err = run(Github(**change), capsys)

    assert code == 1 and out == ""
    assert "Do not act on this issue as the owner's." in err


def test_an_issue_signed_for_another_number_is_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A title and body copied from #5 onto #228 (the number is part of the signature)."""
    code, out, _ = run(Github(body=body(number=5)), capsys)
    assert code == 1 and out == ""


def test_another_key_or_owner_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    for trust in (
        proof.Trust(proof.BOT_LOGIN, Ed25519PrivateKey.generate().public_key(), OWNER_NUMBER),
        proof.Trust(proof.BOT_LOGIN, KEY.public_key(), "999"),
    ):
        with Github().client() as client:
            assert verify.run_cli(NUMBER, client=client, trust=trust) == 1
        assert capsys.readouterr().out == ""


def test_the_wrong_issue_number_in_the_answer_is_an_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, err = run(Github(number=NUMBER + 1), capsys)
    assert (code, out) == (2, "") and "could not read the issue" in err


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404, json={"message": "Not Found"}),
        httpx.Response(403, json={"message": "rate limit"}),
        httpx.Response(500),
        httpx.Response(301, headers={"location": "https://evil.example/x"}),
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json=["a", "list"]),
        httpx.Response(200, json={"number": NUMBER, "title": 5, "body": "x"}),
    ],
    ids=["404", "rate-limit", "500", "redirect", "not-json", "list", "title-not-text"],
)
def test_a_github_problem_is_an_error_not_a_pass(
    capsys: pytest.CaptureFixture[str], response: httpx.Response
) -> None:
    code, out, err = run(Github(response=response), capsys)
    assert code == 2 and out == "" and err.strip()


def test_a_network_error_is_an_error(capsys: pytest.CaptureFixture[str]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow", request=request)

    with verify.make_client(httpx.MockTransport(handler)) as client:
        assert verify.run_cli(NUMBER, client=client, trust=TRUST) == 2
    assert capsys.readouterr().out == ""


def test_the_output_is_ascii_so_terminal_escapes_cannot_arrive_raw(
    capsys: pytest.CaptureFixture[str],
) -> None:
    title = "Fix \u202ethe\u202c thing"  # a bidi override in the title
    text = "Step one\x1b[31m red\nStep two \u2028 \u00fc"
    github = Github(title=title, body=body(title=title, text=text))
    code, out, _ = run(github, capsys)

    assert code == 0
    assert out.isascii() and "\x1b" not in out and "\u202e" not in out
    parsed = json.loads(out)
    assert (parsed["title"], parsed["text"]) == (title, text)


def test_errors_never_repeat_the_issue_text(capsys: pytest.CaptureFixture[str]) -> None:
    marker = "SECRET-TASK-TEXT-42"
    code, out, err = run(Github(body=marker, title=marker), capsys)
    assert code == 1 and out == "" and marker not in err


def test_missing_key_files_mean_not_verified(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(proof, "load_public_key", lambda: "public key: the file is missing")
    with Github().client() as client:
        code = verify.run_cli(NUMBER, client=client)
    captured = capsys.readouterr()
    assert code == 1 and captured.out == ""
    assert "cannot verify: public key: the file is missing" in captured.err

    monkeypatch.setattr(proof, "load_public_key", lambda: KEY.public_key())
    monkeypatch.setattr(proof, "load_owner_id", lambda: None)
    with Github().client() as client:
        assert verify.run_cli(NUMBER, client=client) == 1


def test_a_missing_library_means_not_verified(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(proof, "_ed25519", lambda: None)
    with Github().client() as client:
        code = verify.run_cli(NUMBER, client=client)
    assert code == 1 and capsys.readouterr().out == ""


def test_the_client_refuses_other_hosts_and_methods() -> None:
    client = verify.make_client(httpx.MockTransport(lambda r: httpx.Response(200)))
    with pytest.raises(httpx.UnsupportedProtocol):
        client.get("https://example.com/x")
    with pytest.raises(httpx.UnsupportedProtocol):
        client.post("/repos/x/y/issues/1/comments", json={})
    with pytest.raises(httpx.UnsupportedProtocol):
        client.get("http://api.github.com/x")


def test_a_non_positive_number_is_an_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert verify.run_cli(0) == 2 and verify.run_cli(-3) == 2
    assert capsys.readouterr().out == ""


def test_the_command_needs_no_settings_and_no_environment(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No DISPATCH_ENV_FILE is read: it points at nothing, and verify still runs."""
    monkeypatch.setenv("DISPATCH_ENV_FILE", str(tmp_path / "nope.env"))
    transport_client = Github().client()
    monkeypatch.setattr(verify, "make_client", lambda: transport_client)
    monkeypatch.setattr(verify, "_trust", lambda: TRUST)

    assert cli.main(["verify", str(NUMBER)]) == 0
    assert json.loads(capsys.readouterr().out)["verified"] is True


def test_the_verify_module_reads_no_environment_variable() -> None:
    source = Path(verify.__file__).read_text()
    assert "os.environ" not in source and "getenv" not in source
    assert "Authorization" not in source and "get_secret_value" not in source


def test_the_timer_runs_the_dispatcher_with_the_dispatch_group() -> None:
    """Without the group `cryptography` is missing and every bot issue is refused."""
    unit = (Path(verify.__file__).resolve().parent.parent / "scripts/systemd").joinpath(
        "aether-dispatch-triage.service"
    )
    assert "ExecStart=/usr/bin/env uv run --group dispatch python -m dispatch run\n" in (
        unit.read_text()
    )
