"""The bot's GitHub allowlist (ADR-042 decision 10): three calls, nothing else."""

import json

import httpx
import pytest

from dispatch import proof
from dispatch.bot.github import LABELS, BotGitHub, BotGitHubError

BASE = "/repos/BoxDelta/aether/issues"


class Server:
    def __init__(self, login: str = proof.BOT_LOGIN) -> None:
        self.requests: list[httpx.Request] = []
        self.login = login

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "GET" and request.url.path == "/user":
            return httpx.Response(200, json={"login": self.login})
        if request.method == "POST" and request.url.path == BASE:
            return httpx.Response(201, json={"number": 7, "user": {"login": self.login}})
        return httpx.Response(200, json={})


def make(server: Server | None = None) -> tuple[BotGitHub, Server]:
    server = server or Server()
    return BotGitHub("fake-github-token-2", httpx.MockTransport(server.handler)), server


def full_flow(gh: BotGitHub) -> int:
    number = gh.create_issue("A title", "text")
    gh.edit_body(number, "text\nproof")
    gh.add_labels(number)
    return number


def test_the_three_calls_work_in_order() -> None:
    gh, server = make()
    assert full_flow(gh) == 7
    assert [(r.method, r.url.path) for r in server.requests] == [
        ("POST", BASE),
        ("PATCH", f"{BASE}/7"),
        ("POST", f"{BASE}/7/labels"),
    ]
    labels = json.loads(server.requests[2].content)
    assert labels == {"labels": ["dispatch:auto", "dispatch:claude-only"]}
    assert LABELS == ("dispatch:auto", "dispatch:claude-only")


def test_the_token_is_sent_to_github_only_and_nothing_follows_redirects() -> None:
    gh, server = make()
    full_flow(gh)
    assert all(r.url.host == "api.github.com" and r.url.scheme == "https" for r in server.requests)
    assert all(r.headers["authorization"] == "Bearer fake-github-token-2" for r in server.requests)


def test_a_token_that_is_not_the_machine_users_is_refused_at_the_first_call() -> None:
    gh, _ = make(Server(login="BoxDelta"))
    with pytest.raises(BotGitHubError, match="not the machine user"):
        gh.create_issue("T", "x")
    with pytest.raises(BotGitHubError):  # and nothing can be edited afterwards
        gh.edit_body(7, "x")


def test_the_body_can_be_edited_once() -> None:
    gh, _ = make()
    number = gh.create_issue("T", "x")
    gh.edit_body(number, "x\nproof")
    with pytest.raises(BotGitHubError, match="edited once"):
        gh.edit_body(number, "something else")


def test_only_issues_made_in_this_run_can_be_edited_or_labelled() -> None:
    gh, server = make()
    with pytest.raises(BotGitHubError):
        gh.edit_body(1, "owner issue body")
    with pytest.raises(BotGitHubError):
        gh.add_labels(1)
    assert server.requests == []


def test_labels_wait_for_the_edit() -> None:
    gh, _ = make()
    number = gh.create_issue("T", "x")
    with pytest.raises(BotGitHubError, match="after the edit"):
        gh.add_labels(number)


def test_a_new_issue_is_a_title_and_a_body_only() -> None:
    gh, server = make()
    with pytest.raises(BotGitHubError, match="title and a body only"):
        gh._send("POST", BASE, {"title": "T", "body": "x", "labels": ["dispatch:local-ok"]})
    with pytest.raises(BotGitHubError):
        gh._send("POST", BASE, {"title": "T", "body": "x", "assignees": ["someone"]})
    assert server.requests == []


def test_an_edit_may_change_only_the_body() -> None:
    gh, server = make()
    number = gh.create_issue("T", "x")
    sent = len(server.requests)
    with pytest.raises(BotGitHubError, match="only the body"):
        gh._send("PATCH", f"{BASE}/{number}", {"body": "b", "state": "closed"})
    with pytest.raises(BotGitHubError, match="only the body"):
        gh._send("PATCH", f"{BASE}/{number}", {"title": "renamed"})
    assert len(server.requests) == sent


@pytest.mark.parametrize(
    "labels",
    [
        ["dispatch:local-ok"],
        ["dispatch:auto"],
        ["dispatch:auto", "dispatch:claude-only", "dispatch:local-ok"],
        ["dispatch:claude-only", "dispatch:auto"],  # exact body, exact order
        [],
    ],
)
def test_only_the_two_labels_in_that_form_are_allowed(labels: list[str]) -> None:
    gh, _ = make()
    number = gh.create_issue("T", "x")
    gh.edit_body(number, "x\nproof")
    with pytest.raises(BotGitHubError, match="exactly the two labels"):
        gh._send("POST", f"{BASE}/{number}/labels", {"labels": labels})


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", BASE),
        ("GET", f"{BASE}/7"),
        ("DELETE", f"{BASE}/7"),
        ("PUT", f"{BASE}/7/labels"),
        ("POST", f"{BASE}/7/comments"),
        ("POST", "/repos/BoxDelta/aether/pulls"),
        ("PUT", "/repos/BoxDelta/aether/pulls/3/merge"),
        ("POST", "/repos/someone/else/issues"),
        ("PATCH", "/repos/BoxDelta/aether"),
        ("POST", "/user/repos"),
        ("PATCH", f"{BASE}/7/"),
        ("PATCH", f"{BASE}/07"),
        ("PATCH", f"{BASE}/7/../8"),
        ("POST", f"{BASE}?labels=x"),
    ],
)
def test_everything_else_is_refused_before_it_is_sent(method: str, path: str) -> None:
    gh, server = make()
    gh.create_issue("T", "x")
    sent = len(server.requests)
    payload = {"title": "T", "body": "x"} if method == "POST" else {"body": "x"}
    with pytest.raises(BotGitHubError):
        gh._send(method, path, payload)
    assert len(server.requests) == sent


def test_another_host_is_refused() -> None:
    gh, server = make()
    with pytest.raises(BotGitHubError, match="not an allowed"):
        gh._client.post("https://evil.example/repos/BoxDelta/aether/issues", content=b"{}")
    with pytest.raises(BotGitHubError, match="not an allowed"):
        gh._client.post("http://api.github.com/repos/BoxDelta/aether/issues", content=b"{}")
    assert server.requests == []


def test_github_errors_become_a_fixed_message_without_the_response_or_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"message": "SECRET-RESPONSE-TEXT"})

    gh = BotGitHub("fake-github-token-2", httpx.MockTransport(handler))
    with pytest.raises(BotGitHubError) as caught:
        gh.create_issue("T", "x")
    assert str(caught.value) == "GitHub request failed"
    assert "SECRET" not in repr(caught.value) and "fake-github-token" not in repr(caught.value)


def test_a_redirect_is_an_error_not_followed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(301, headers={"location": "https://evil.example/x"})

    gh = BotGitHub("fake-github-token-2", httpx.MockTransport(handler))
    with pytest.raises(BotGitHubError, match="GitHub request failed"):
        gh.create_issue("T", "x")


@pytest.mark.parametrize(
    "answer",
    [
        {"user": {"login": proof.BOT_LOGIN}},
        {"number": True, "user": {"login": proof.BOT_LOGIN}},
        {"number": 0, "user": {"login": proof.BOT_LOGIN}},
    ],
)
def test_an_issue_without_a_real_number_is_an_error(answer: dict[str, object]) -> None:
    gh = BotGitHub(
        "fake-github-token-2", httpx.MockTransport(lambda r: httpx.Response(201, json=answer))
    )
    with pytest.raises(BotGitHubError):
        gh.create_issue("T", "x")


def test_the_identity_check_reads_user_once_and_refuses_another_account() -> None:
    gh, server = make()
    gh.check_identity()
    gh.check_identity()
    assert [(r.method, r.url.path) for r in server.requests] == [("GET", "/user")]

    other, _ = make(Server(login="BoxDelta"))
    with pytest.raises(BotGitHubError, match="not the machine user"):
        other.check_identity()


def test_get_user_is_the_only_read_allowed() -> None:
    gh, server = make()
    for path in (BASE, f"{BASE}/7", "/user/emails", "/repos/BoxDelta/aether"):
        with pytest.raises(BotGitHubError):
            gh._send("GET", path, {})
    assert server.requests == []


def test_a_patch_that_failed_still_uses_up_the_edit() -> None:
    """GitHub may have applied it before the error: the issue is not editable again."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(201, json={"number": 7, "user": {"login": proof.BOT_LOGIN}})
        return httpx.Response(500)

    gh = BotGitHub("fake-github-token-2", httpx.MockTransport(handler))
    number = gh.create_issue("T", "x")
    with pytest.raises(BotGitHubError, match="GitHub request failed"):
        gh.edit_body(number, "x\nproof")
    with pytest.raises(BotGitHubError, match="edited once"):
        gh.edit_body(number, "x\nproof again")


@pytest.mark.parametrize(
    "url",
    [
        "https://api.github.com:8443/repos/BoxDelta/aether/issues",
        "https://user:pw@api.github.com/repos/BoxDelta/aether/issues",
        "https://api.github.com/repos/BoxDelta/aether/issues?x=1",
    ],
)
def test_ports_user_info_and_queries_are_refused(url: str) -> None:
    gh, server = make()
    with pytest.raises(BotGitHubError, match="not an allowed"):
        gh._client.post(url, content=b'{"title":"T","body":"x"}')
    assert server.requests == []
