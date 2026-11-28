"""The bot's GitHub client (ADR-042 decision 10): an allowlist, enforced before a request leaves
the process. It can do exactly three things, for this repository only:

1. create an issue;
2. edit the body of an issue it created in this run, **once**, and only the body;
3. add exactly the two labels, to an issue it created and already edited.

Anything else (comments, other labels, other issues, closing, merging, reading) is refused.
This binds only the honest bot: a stolen token is a full ``public_repo`` token of the machine
user (ADR-042 Limits). The token is sent only to ``api.github.com``, and a token that is not
the machine user's is refused.
"""

import json
import re
from typing import Any

import httpx

from dispatch import proof

API_HOST = "api.github.com"
TIMEOUT_S = 20.0
LABELS = ("dispatch:auto", "dispatch:claude-only")
_LABEL_BODY = json.dumps({"labels": list(LABELS)}, separators=(",", ":")).encode()
_REPO = f"/repos/{proof.REPOSITORY}"
_ISSUES = re.compile(re.escape(f"{_REPO}/issues"))
_ONE_ISSUE = re.compile(re.escape(f"{_REPO}/issues/") + r"([1-9][0-9]{0,9})")
_LABELS = re.compile(re.escape(f"{_REPO}/issues/") + r"([1-9][0-9]{0,9})/labels")


class BotGitHubError(Exception):
    """A GitHub call was refused or failed. The message never contains issue text or a token."""


class BotGitHub:
    def __init__(self, token: str, transport: httpx.BaseTransport | None = None) -> None:
        self._created: set[int] = set()
        self._edited: set[int] = set()
        self._checked_user = False
        self._client = httpx.Client(
            base_url=f"https://{API_HOST}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=TIMEOUT_S,
            follow_redirects=False,
            trust_env=False,
            event_hooks={"request": [self._guard]},
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    # --- the allowlist ---------------------------------------------------------------

    def _guard(self, request: httpx.Request) -> None:
        url = request.url
        if (
            url.host != API_HOST
            or url.scheme != "https"
            or url.port not in (None, 443)
            or url.userinfo
            or url.query
        ):
            raise BotGitHubError("refused: not an allowed bot request")
        method, path, body = request.method, url.path, request.content
        if method == "GET" and path == "/user":
            return  # the one harmless read: whose token is this

        if method == "POST" and _ISSUES.fullmatch(path):
            if set(_json_object(body)) != {"title", "body"}:
                raise BotGitHubError("refused: a new issue has a title and a body only")
            return
        edit = _ONE_ISSUE.fullmatch(path)
        if method == "PATCH" and edit:
            number = int(edit.group(1))
            if number not in self._created or number in self._edited:
                raise BotGitHubError("refused: the body is edited once, on the new issue")
            if set(_json_object(body)) != {"body"}:
                raise BotGitHubError("refused: only the body may change")
            self._edited.add(number)  # marked before it is sent: a failed answer does not reopen it
            return
        label = _LABELS.fullmatch(path)
        if method == "POST" and label:
            number = int(label.group(1))
            if number not in self._edited or body != _LABEL_BODY:
                raise BotGitHubError("refused: exactly the two labels, after the edit")
            return
        raise BotGitHubError("refused: not an allowed bot request")

    def check_identity(self) -> None:
        """The token is the machine user's, checked with a read before anything is created."""
        if self._checked_user:
            return
        try:
            response = self._client.get("/user")
            response.raise_for_status()
            data = response.json()
        except BotGitHubError:
            raise
        except (httpx.HTTPError, ValueError):
            raise BotGitHubError("GitHub request failed") from None
        login = data.get("login") if isinstance(data, dict) else None
        if login != proof.BOT_LOGIN:
            raise BotGitHubError("the token is not the machine user's")
        self._checked_user = True

    # --- the three calls ---------------------------------------------------------------

    def create_issue(self, title: str, body: str) -> int:
        data = self._send("POST", f"{_REPO}/issues", {"title": title, "body": body})
        number, user = data.get("number"), data.get("user")
        login = user.get("login") if isinstance(user, dict) else None
        if login != proof.BOT_LOGIN:
            raise BotGitHubError("the token is not the machine user's")
        if not isinstance(number, int) or isinstance(number, bool) or number < 1:
            raise BotGitHubError("GitHub answered an issue without a number")
        self._remember(number)
        return number

    def _remember(self, number: int) -> None:
        """Only issues made in this run can be edited; forget the oldest beyond 200."""
        self._created.add(number)
        for old in sorted(self._created)[:-200]:
            self._created.discard(old)
            self._edited.discard(old)

    def edit_body(self, number: int, body: str) -> None:
        self._send("PATCH", f"{_REPO}/issues/{int(number)}", {"body": body})

    def add_labels(self, number: int) -> None:
        self._send("POST", f"{_REPO}/issues/{int(number)}/labels", {"labels": list(LABELS)})

    def _send(self, method: str, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        content = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
        try:
            response = self._client.request(
                method, path, content=content, headers={"Content-Type": "application/json"}
            )
            response.raise_for_status()
            data = response.json()
        except BotGitHubError:
            raise
        except (httpx.HTTPError, ValueError):
            raise BotGitHubError("GitHub request failed") from None
        return data if isinstance(data, dict) else {"items": data}


def _json_object(body: bytes) -> dict[str, Any]:
    try:
        data = json.loads(body)
    except ValueError:
        raise BotGitHubError("refused: not a JSON object") from None
    if not isinstance(data, dict):
        raise BotGitHubError("refused: not a JSON object")
    return data
