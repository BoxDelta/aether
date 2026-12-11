"""scripts/systemd/system/aether-bot.service (ADR-042 decisions 1 and 2): the hardening the ADR
lists is really in the unit, and the unit runs the bot's own entry point as its own user."""

import configparser
from pathlib import Path

UNIT = Path(__file__).resolve().parent.parent / "scripts/systemd/system/aether-bot.service"


def service() -> dict[str, list[str]]:
    """The [Service] section; a key set several times keeps all its values."""
    values: dict[str, list[str]] = {}
    in_service = False
    for raw in UNIT.read_text().splitlines():
        line = raw.strip()
        if line.startswith("["):
            in_service = line == "[Service]"
        elif in_service and "=" in line and not line.startswith("#"):
            key, _, value = line.partition("=")
            values.setdefault(key.strip(), []).append(value.strip())
    return values


def test_it_runs_as_its_own_user_from_a_root_owned_checkout() -> None:
    s = service()
    assert s["User"] == ["aether-bot"] and s["Group"] == ["aether-bot"]
    assert s["WorkingDirectory"] == ["/opt/aether-bot/repo"]
    assert s["ExecStart"] == ["/opt/aether-bot/venv/bin/python -m dispatch.bot"]
    assert "python -m dispatch bot" not in UNIT.read_text()  # not the dispatcher's entry point


def test_it_is_a_system_unit_installed_for_boot() -> None:
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.optionxform = str  # type: ignore[assignment,method-assign]
    parser.read_string(UNIT.read_text())
    assert parser["Install"]["WantedBy"] == "multi-user.target"
    assert parser["Unit"]["After"] == "network-online.target"


def test_the_hardening_the_adr_lists_is_there() -> None:
    s = service()
    yes = [
        "NoNewPrivileges",
        "ProtectSystem=strict",
        "ProtectHome",
        "PrivateTmp",
        "PrivateDevices",
        "ProtectKernelTunables",
        "ProtectKernelModules",
        "ProtectKernelLogs",
        "ProtectControlGroups",
        "RestrictNamespaces",
        "RestrictSUIDSGID",
        "LockPersonality",
    ]
    for key in yes:
        name, _, value = key.partition("=")
        assert s[name] == [value or "yes"], key
    assert s["ProtectProc"] == ["invisible"] and s["ProcSubset"] == ["pid"]
    assert s["UMask"] == ["0077"]
    assert s["CapabilityBoundingSet"] == [""] and s["AmbientCapabilities"] == [""]
    assert s["RestrictAddressFamilies"] == ["AF_INET AF_INET6"]
    assert "@system-service" in s["SystemCallFilter"][0]


def test_it_writes_only_to_its_own_state_folder() -> None:
    s = service()
    assert s["StateDirectory"] == ["aether-bot"] and s["StateDirectoryMode"] == ["0700"]
    assert "ReadWritePaths" not in s and s["ProtectSystem"] == ["strict"]


def test_the_network_deny_list_covers_everything_local_and_the_resolver_is_allowed() -> None:
    s = service()
    deny = s["IPAddressDeny"][0].split()
    for needed in (
        "localhost",
        "link-local",
        "multicast",
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "100.64.0.0/10",
        "fc00::/7",
    ):
        assert needed in deny, needed
    assert s["IPAddressAllow"] == ["127.0.0.53"]


def test_it_is_limited_in_memory_and_tasks_and_restarts_slowly() -> None:
    s = service()
    assert s["MemoryMax"] == ["300M"] and s["TasksMax"] == ["64"]
    assert s["Restart"] == ["on-failure"] and int(s["RestartSec"][0]) >= 30


def test_it_holds_no_secret_and_reads_no_user_files() -> None:
    lines = [x for x in UNIT.read_text().splitlines() if x.strip() and not x.startswith("#")]
    text = "\n".join(lines)
    assert "EnvironmentFile" not in text and "TOKEN" not in text.upper()
    assert "/home" not in text and "/root" not in text
