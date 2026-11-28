"""Dispatcher settings (ADR-030 §Credentials).

Read only from the env file named by ``DISPATCH_ENV_FILE`` (default
``~/.config/aether-dispatch/dispatch.env``), never from the process environment,
so a stray shell variable cannot redirect the token. The file must not be
readable by group or others. Secret values are ``SecretStr`` and never printed.
"""

import ipaddress
import os
import re
import stat
import sys
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from dispatch.proof import BOT_LOGIN

DEFAULT_ENV_FILE = Path("~/.config/aether-dispatch/dispatch.env")
ENV_FILE_VAR = "DISPATCH_ENV_FILE"

# GitHub user and repository names: letters, digits, '-', '_', '.'.
_NAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,99})$")
_LOOPBACK_NAMES = frozenset({"localhost"})


class ConfigError(Exception):
    """Settings are missing or unsafe. The message never contains a secret value."""


class DispatchSettings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", case_sensitive=False)

    dispatch_github_token: SecretStr = Field(min_length=1)
    dispatch_litellm_key: SecretStr = Field(min_length=1)
    dispatch_litellm_url: str
    dispatch_owner: str
    dispatch_repo: str
    # Optional: only `triage --notify` needs it (ADR-030, #135). A credential.
    dispatch_discord_webhook: SecretStr | None = None

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],  # noqa: ARG003 - fixed pydantic-settings signature
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,  # noqa: ARG003
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,  # noqa: ARG003
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # The env file only: process environment variables are ignored on purpose.
        return (init_settings, dotenv_settings)

    @field_validator("dispatch_owner", "dispatch_repo")
    @classmethod
    def _plain_name(cls, value: str) -> str:
        if not _NAME.fullmatch(value):
            raise ValueError("must be a plain GitHub user or repository name")
        return value

    @field_validator("dispatch_owner")
    @classmethod
    def _owner_is_not_the_bot(cls, value: str) -> str:
        # The machine user is pinned in code (proof.BOT_LOGIN, #225); it is never the owner.
        if value.lower() == BOT_LOGIN.lower():
            raise ValueError("must not be the machine user")
        return value

    @field_validator("dispatch_litellm_url")
    @classmethod
    def _loopback_url(cls, value: str) -> str:
        # LiteLLM is bound to 127.0.0.1 (ADR-030 §Scope); its key never leaves the PC.
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise ValueError("must be an http(s) URL")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("must not carry credentials, a query or a fragment")
        if not _is_loopback(parts.hostname):
            raise ValueError("must point at a loopback address")
        return value.rstrip("/")

    @field_validator("dispatch_discord_webhook", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("dispatch_discord_webhook")
    @classmethod
    def _discord_webhook(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not is_discord_webhook(value.get_secret_value()):
            # The message never repeats the value: the URL is the credential.
            raise ValueError("must be https://discord.com/api/webhooks/...")
        return value


WEBHOOK_HOST = "discord.com"
WEBHOOK_PATH = "/api/webhooks/"
_WEBHOOK_PATH = re.compile(r"/api/webhooks/\d+/[A-Za-z0-9_-]+")


def is_discord_webhook(url: str) -> bool:
    """https, host exactly discord.com (no port or user info), path /api/webhooks/..."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and parts.netloc == WEBHOOK_HOST
        and parts.hostname == WEBHOOK_HOST
        and port is None
        and _WEBHOOK_PATH.fullmatch(parts.path) is not None
        and not parts.query
        and not parts.fragment
    )


def _is_loopback(host: str) -> bool:
    if host.lower() in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def env_file_path() -> Path:
    raw = os.environ.get(ENV_FILE_VAR)
    return (Path(raw) if raw else DEFAULT_ENV_FILE).expanduser()


def load_settings(path: Path | None = None) -> DispatchSettings:
    """Load settings from ``path`` (default: ``env_file_path()``).

    Raises ``ConfigError`` if the file is missing, readable by group or others,
    or has a missing or invalid value. Errors name fields, never values.
    """
    env_file = path or env_file_path()
    try:
        mode = env_file.stat().st_mode
    except OSError as exc:
        raise ConfigError(f"env file not found: {env_file}") from exc
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise ConfigError(f"env file must be mode 600: {env_file}")
    _warn_if_bot_login_is_set(env_file)
    try:
        return DispatchSettings(_env_file=env_file)
    except ValueError as exc:
        fields = sorted({str(err["loc"][0]) for err in _errors(exc) if err.get("loc")})
        raise ConfigError(f"invalid or missing settings: {', '.join(fields)}") from None


_STALE_BOT_LOGIN = re.compile(r"^\s*(?:export\s+)?DISPATCH_BOT_LOGIN\s*=", re.MULTILINE)


def _warn_if_bot_login_is_set(env_file: Path) -> None:
    """The bot login is pinned in code (#225). An old line in the file changes nothing;
    say so, so nobody thinks it still does."""
    try:
        text = env_file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return  # the settings load reports an unreadable file
    if _STALE_BOT_LOGIN.search(text):
        print(
            "warning: DISPATCH_BOT_LOGIN in the env file is ignored; "
            f"the machine user is {BOT_LOGIN} (pinned in code, #225)",
            file=sys.stderr,
        )


def _errors(exc: ValueError) -> list[dict[str, tuple[object, ...]]]:
    errors = getattr(exc, "errors", None)
    return list(errors(include_input=False)) if callable(errors) else []
