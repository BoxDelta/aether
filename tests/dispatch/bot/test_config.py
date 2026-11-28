"""The bot's settings and key files (ADR-042 decision 10): only the bot's user, mode 600."""

import os
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dispatch.bot import config
from dispatch.bot.config import BotConfigError

ENV = """\
BOT_OWNER_DISCORD_ID=111111111111111111
BOT_GUILD_ID=222222222222222222
BOT_CHANNEL_ID=333333333333333333
DISCORD_BOT_TOKEN=fake-discord-token-1
BOT_GITHUB_TOKEN="fake-github-token-2"
"""


def folder(tmp_path: Path) -> Path:
    tmp_path.chmod(0o700)
    return tmp_path


def private(path: Path, content: str | bytes, mode: int = 0o600) -> Path:
    path.write_bytes(content.encode() if isinstance(content, str) else content)
    path.chmod(mode)
    return path


def test_the_settings_load(tmp_path: Path) -> None:
    path = private(folder(tmp_path) / "bot.env", ENV)
    settings = config.load_settings(path)
    assert (settings.owner_id, settings.guild_id, settings.channel_id) == (
        111111111111111111,
        222222222222222222,
        333333333333333333,
    )
    assert settings.secrets()[1] == "fake-github-token-2"  # quotes are stripped
    assert settings.secrets() == ("fake-discord-token-1", "fake-github-token-2")


def test_secrets_are_not_in_the_repr(tmp_path: Path) -> None:
    settings = config.load_settings(private(folder(tmp_path) / "bot.env", ENV))
    assert "fake-discord-token" not in repr(settings) and "fake-github-token" not in repr(settings)


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o644, 0o660, 0o666])
def test_a_file_others_can_read_or_write_is_refused(tmp_path: Path, mode: int) -> None:
    path = private(folder(tmp_path) / "bot.env", ENV, mode)
    with pytest.raises(BotConfigError, match="mode 600"):
        config.load_settings(path)


def test_a_file_owned_by_someone_else_is_refused(tmp_path: Path) -> None:
    path = private(folder(tmp_path) / "bot.env", ENV)
    with pytest.raises(BotConfigError, match="not owned by the bot's user"):
        config.load_settings(path, uid=os.getuid() + 1)


def test_a_symlink_is_refused(tmp_path: Path) -> None:
    real = private(folder(tmp_path) / "real.env", ENV)
    link = tmp_path / "bot.env"
    link.symlink_to(real)
    with pytest.raises(BotConfigError, match="symbolic link"):
        config.load_settings(link)


def test_a_folder_others_can_write_is_refused(tmp_path: Path) -> None:
    path = private(folder(tmp_path) / "bot.env", ENV)
    tmp_path.chmod(0o770)
    try:
        with pytest.raises(BotConfigError, match="folder is writable"):
            config.load_settings(path)
    finally:
        tmp_path.chmod(0o700)


def test_a_missing_or_huge_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(BotConfigError, match="missing"):
        config.load_settings(folder(tmp_path) / "nope.env")
    path = private(tmp_path / "bot.env", "A=b\n" * 5000)
    with pytest.raises(BotConfigError, match="too large"):
        config.load_settings(path)


@pytest.mark.parametrize(
    ("old", "new", "field"),
    [
        (
            "BOT_OWNER_DISCORD_ID=111111111111111111",
            "BOT_OWNER_DISCORD_ID=abc",
            "BOT_OWNER_DISCORD_ID",
        ),
        ("BOT_GUILD_ID=222222222222222222", "BOT_GUILD_ID=0", "BOT_GUILD_ID"),
        ("BOT_CHANNEL_ID=333333333333333333", "", "BOT_CHANNEL_ID"),
        ("DISCORD_BOT_TOKEN=fake-discord-token-1", "DISCORD_BOT_TOKEN=short", "DISCORD_BOT_TOKEN"),
        (
            "DISCORD_BOT_TOKEN=fake-discord-token-1",
            "DISCORD_BOT_TOKEN=has space here",
            "DISCORD_BOT_TOKEN",
        ),
        ('BOT_GITHUB_TOKEN="fake-github-token-2"', "", "BOT_GITHUB_TOKEN"),
    ],
)
def test_a_bad_or_missing_setting_names_the_field_not_the_value(
    tmp_path: Path, old: str, new: str, field: str
) -> None:
    path = private(folder(tmp_path) / "bot.env", ENV.replace(old, new))
    with pytest.raises(BotConfigError) as caught:
        config.load_settings(path)
    assert field in str(caught.value)
    assert "fake-" not in str(caught.value) and "abc" not in str(caught.value)


def test_a_duplicate_or_malformed_line_is_refused(tmp_path: Path) -> None:
    path = private(folder(tmp_path) / "bot.env", ENV + "BOT_GUILD_ID=5\n")
    with pytest.raises(BotConfigError, match="set twice"):
        config.load_settings(path)
    path = private(tmp_path / "bad.env", ENV + "this is not a setting\n")
    with pytest.raises(BotConfigError, match="not NAME=value"):
        config.load_settings(path)


def test_comments_and_blank_lines_are_fine(tmp_path: Path) -> None:
    path = private(folder(tmp_path) / "bot.env", "# the bot\n\n" + ENV)
    assert config.load_settings(path).owner_id == 111111111111111111


def test_the_signing_key_loads_only_from_a_private_ed25519_pem(tmp_path: Path) -> None:
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    path = private(folder(tmp_path) / "proof.key", pem)
    loaded = config.load_private_key(path)
    assert loaded.public_key().public_bytes_raw() == key.public_key().public_bytes_raw()

    open_key = private(tmp_path / "open.key", pem, 0o644)
    with pytest.raises(BotConfigError, match="mode 600"):
        config.load_private_key(open_key)

    other = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    with pytest.raises(BotConfigError, match="not an Ed25519 key"):
        config.load_private_key(private(tmp_path / "ec.key", other))

    with pytest.raises(BotConfigError, match="not a PEM private key"):
        config.load_private_key(private(tmp_path / "junk.key", "not a key"))


def test_an_encrypted_key_is_refused_without_a_password_prompt(tmp_path: Path) -> None:
    pem = Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(b"a-password"),
    )
    with pytest.raises(BotConfigError, match="without a password"):
        config.load_private_key(private(folder(tmp_path) / "enc.key", pem))


def test_a_fifo_is_refused_without_blocking(tmp_path: Path) -> None:
    path = folder(tmp_path) / "bot.env"
    os.mkfifo(path, 0o600)
    with pytest.raises(BotConfigError, match="not a regular file"):
        config.load_settings(path)


def test_a_symlinked_folder_is_refused(tmp_path: Path) -> None:
    real = folder(tmp_path) / "real"
    real.mkdir(mode=0o700)
    private(real / "bot.env", ENV)
    link = tmp_path / "etc"
    link.symlink_to(real)
    with pytest.raises(BotConfigError, match="real folder"):
        config.load_settings(link / "bot.env")
