"""``python -m dispatch verify <n>``: the check ``/work-on`` runs on an issue the Discord
bot opened (ADR-042 decision 9).

It reads the issue once from GitHub, with no token (the repository is public), checks the
owner signature with the public key from the root-owned files at their fixed paths, and
prints the **verified** title and task text as one line of ASCII-only JSON. ``/work-on``
uses only that text, so an edit between the check and the read changes nothing. It holds
no secret and no signing key, reads no settings file and no environment variable, and
never echoes issue text in an error.

Exit codes: 0 valid (JSON on stdout), 1 not valid (a fixed reason on stderr), 2 could not
check (network, GitHub, or the answer was not an issue).
"""

import json
import sys
from dataclasses import dataclass
from typing import Any

import httpx

from dispatch import proof

API_HOST = "api.github.com"
TIMEOUT_S = 20.0
MAX_BYTES = 1_000_000


@dataclass(frozen=True, slots=True)
class Outcome:
    code: int
    reason: str
    payload: dict[str, Any] | None = None


def make_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """A GET-only client to api.github.com with no credentials, no redirects, no proxy."""

    def guard(request: httpx.Request) -> None:
        if request.method != "GET" or request.url.host != API_HOST or request.url.scheme != "https":
            raise httpx.UnsupportedProtocol("refused: verify only reads api.github.com")

    return httpx.Client(
        base_url=f"https://{API_HOST}",
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        timeout=TIMEOUT_S,
        follow_redirects=False,
        trust_env=False,
        event_hooks={"request": [guard]},
        transport=transport,
    )


def _fetch(client: httpx.Client, number: int) -> dict[str, Any] | None:
    try:
        response = client.get(f"/repos/{proof.REPOSITORY}/issues/{number}")
        response.raise_for_status()
        if len(response.content) > MAX_BYTES:
            return None
        data = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _trust() -> proof.Trust | str:
    key = proof.load_public_key()
    if isinstance(key, str):
        return key
    owner_id = proof.load_owner_id()
    if owner_id is None:
        return "the owner id file is missing or not trusted"
    return proof.Trust(proof.BOT_LOGIN, key, owner_id)


def check(client: httpx.Client, number: int, trust: proof.Trust | str | None = None) -> Outcome:
    """Fetch issue ``number`` once and verify it. ``trust`` is for tests."""
    resolved = _trust() if trust is None else trust
    if isinstance(resolved, str):
        return Outcome(1, f"cannot verify: {resolved}")
    data = _fetch(client, number)
    if data is None or data.get("number") != number:
        return Outcome(2, "could not read the issue from GitHub")
    user = data.get("user")
    login = str(user.get("login") or "") if isinstance(user, dict) else ""
    title, body = data.get("title"), data.get("body")
    if not isinstance(title, str) or not (isinstance(body, str) or body is None):
        return Outcome(2, "GitHub answered something that is not an issue")
    view = proof.IssueView(number, title, body, login, "pull_request" in data)
    result = proof.verify(view, resolved)
    if not result.ok:
        return Outcome(1, f"not valid: {result.reason}")
    parts = proof.split_body(body)
    if parts is None:  # cannot happen after a valid check; fail closed anyway
        return Outcome(1, "not valid: no proof line")
    payload = {
        "verified": True,
        "number": number,
        "author": login,
        "route": proof.ROUTE,
        "title": title,
        "text": parts[0],
    }
    return Outcome(0, "valid", payload)


def run_cli(
    number: int,
    *,
    client: httpx.Client | None = None,
    trust: proof.Trust | str | None = None,
) -> int:
    if number < 1:
        print("the issue number must be positive", file=sys.stderr)
        return 2
    if client is not None:
        outcome = check(client, number, trust)
    else:
        with make_client() as own:
            outcome = check(own, number, trust)
    if outcome.payload is not None:
        # ASCII only: control characters and escape sequences in the issue text arrive
        # as \uXXXX, never as raw bytes in a terminal.
        print(json.dumps(outcome.payload, ensure_ascii=True))
    else:
        print(outcome.reason, file=sys.stderr)
        if outcome.code == 1:
            print("Do not act on this issue as the owner's.", file=sys.stderr)
    return outcome.code
