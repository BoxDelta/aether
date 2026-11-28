"""The bot's settings and signing key (ADR-042 decision 10), read from files only the bot's
Linux user can read: ``/etc/aether-bot/bot.env`` and ``/etc/aether-bot/proof.key``.

A file is used only if it is a regular file owned by the user running the bot, with no
group or other permissions, in a folder only that user (or root) can write, and not a
symlink; it is opened without following links and checked on the open descriptor.
Errors name a field or a file, never a value.
"""

import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

BOT_ENV = Path("/etc/aether-bot/bot.env")
KEY_FILE = Path("/etc/aether-bot/proof.key")
STATE_DIR = Path("/var/lib/aether-bot")
MAX_FILE_BYTES = 8192

_ID = re.compile(r"[1-9][0-9]{0,19}")
_TOKEN = re.compile(r"\S{8,500}")
_LINE = re.compile(r"\s*([A-Z][A-Z0-9_]*)\s*=\s*(.*?)\s*")


class BotConfigError(Exception):
    """A setting or key file is missing or unsafe. The message never contains a value."""


@dataclass(frozen=True)
class BotSettings:
    owner_id: int
    guild_id: int
    channel_id: int
    discord_token: str = field(repr=False)
    github_token: str = field(repr=False)

    def secrets(self) -> tuple[str, ...]:
        """The values the log redactor must hide."""
        return (self.discord_token, self.github_token)


def read_private_file(path: Path, uid: int | None = None) -> bytes:
    """The bytes of a file only ``uid`` (default: this user) can read."""
    owner = os.getuid() if uid is None else uid
    try:
        parent = path.parent.lstat()
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except OSError:
        raise BotConfigError(f"{path.name}: missing, or a symbolic link") from None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or not stat.S_ISDIR(parent.st_mode):
            raise BotConfigError(f"{path.name}: not a regular file in a real folder")
        if info.st_uid != owner:
            raise BotConfigError(f"{path.name}: not owned by the bot's user")
        if info.st_mode & 0o077:
            raise BotConfigError(f"{path.name}: must be mode 600")
        if parent.st_uid not in (owner, 0) or parent.st_mode & 0o022:
            raise BotConfigError(f"{path.name}: its folder is writable by others")
        with os.fdopen(descriptor, "rb", closefd=False) as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
    except OSError:
        raise BotConfigError(f"{path.name}: cannot be read") from None
    finally:
        os.close(descriptor)
    if len(data) > MAX_FILE_BYTES:
        raise BotConfigError(f"{path.name}: too large")
    return data


def _parse(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _LINE.fullmatch(line)
        if match is None:
            raise BotConfigError("bot.env: a line is not NAME=value")
        name, value = match.groups()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if name in values:
            raise BotConfigError(f"bot.env: {name} is set twice")
        values[name] = value
    return values


def _id(values: dict[str, str], name: str) -> int:
    value = values.get(name, "")
    if not _ID.fullmatch(value):
        raise BotConfigError(f"bot.env: {name} must be a Discord ID (digits)")
    return int(value)


def _token(values: dict[str, str], name: str) -> str:
    value = values.get(name, "")
    if not _TOKEN.fullmatch(value):
        raise BotConfigError(f"bot.env: {name} is missing or not a token")
    return value


def load_settings(path: Path = BOT_ENV, uid: int | None = None) -> BotSettings:
    try:
        text = read_private_file(path, uid).decode("utf-8")
    except UnicodeDecodeError:
        raise BotConfigError("bot.env: not UTF-8 text") from None
    values = _parse(text)
    return BotSettings(
        owner_id=_id(values, "BOT_OWNER_DISCORD_ID"),
        guild_id=_id(values, "BOT_GUILD_ID"),
        channel_id=_id(values, "BOT_CHANNEL_ID"),
        discord_token=_token(values, "DISCORD_BOT_TOKEN"),
        github_token=_token(values, "BOT_GITHUB_TOKEN"),
    )


def load_private_key(path: Path = KEY_FILE, uid: int | None = None) -> "Ed25519PrivateKey":
    """The bot's Ed25519 signing key (PEM, no password). Only the bot's user can read it."""
    data = read_private_file(path, uid)
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    except ImportError:
        raise BotConfigError("cryptography is not installed") from None
    try:
        key = serialization.load_pem_private_key(data, password=None)
    except (ValueError, TypeError):
        raise BotConfigError(f"{path.name}: not a PEM private key without a password") from None
    if not isinstance(key, Ed25519PrivateKey):
        raise BotConfigError(f"{path.name}: not an Ed25519 key")
    return key
