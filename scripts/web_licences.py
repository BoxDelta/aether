"""Licence check for the web UI's npm lockfile (Sentinel, #243).

Reads ``web/package-lock.json`` and fails if any package has a licence that is not on the
allowed list, or none at all. Allowed means compatible with this project's Apache-2.0
licence for what we ship or build with: permissive licences everywhere, and a few
narrower ones only for the packages named (docs/web-dependencies.md explains each).
A new package with another licence fails until the owner reviews it and this list and
that document say why.

Usage: python3 scripts/web_licences.py [path/to/package-lock.json]
Exit codes: 0 all fine, 1 a problem was found, 2 the file could not be read.
"""

import json
import re
import sys
from collections.abc import Mapping
from pathlib import Path

DEFAULT_LOCK = Path(__file__).resolve().parent.parent / "web" / "package-lock.json"

# Permissive licences: allowed for any package.
PERMISSIVE = frozenset(
    {"MIT", "ISC", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "0BSD", "BlueOak-1.0.0"}
)

# Narrower licences, allowed only for these packages and why. An entry ending in `-*` also
# allows the platform builds (`lightningcss-linux-x64-gnu`); nothing else matches by prefix.
# OFL-1.1: the two self-hosted fonts (bundled; the licence allows it).
# MPL-2.0: lightningcss, a build tool (file-level copyleft, not shipped in the output).
# CC-BY-4.0: caniuse-lite, browser-support data used at build time.
NARROW: dict[str, tuple[str, ...]] = {
    "OFL-1.1": ("@fontsource/inter", "@fontsource/jetbrains-mono"),
    "MPL-2.0": ("lightningcss", "lightningcss-*"),
    "CC-BY-4.0": ("caniuse-lite",),
}

# The platform builds of lightningcss: lightningcss-<os>-<cpu>[-<abi>].
PLATFORM_BUILD = re.compile(
    r"lightningcss-(?:linux|darwin|win32|freebsd|android)-[a-z0-9]+(?:-[a-z0-9]+)*"
)


def narrow_ok(licence: str, name: str) -> bool:
    for allowed in NARROW.get(licence, ()):
        if allowed.endswith("-*"):
            if PLATFORM_BUILD.fullmatch(name):
                return True
        elif name == allowed:
            return True
    return False


def package_name(key: str) -> str:
    """``node_modules/@a/b/node_modules/c`` -> ``c`` (the innermost package)."""
    return key.rsplit("node_modules/", 1)[-1]


def problems(lock: Mapping[str, object]) -> list[str]:
    packages = lock.get("packages")
    if not isinstance(packages, dict) or not packages:
        return ["the lockfile has no packages"]
    found: list[str] = []
    for key, info in sorted(packages.items()):
        if not key:
            continue  # the root project itself
        name = package_name(key)
        if not isinstance(info, dict):
            found.append(f"{name}: the lockfile entry is not an object")
            continue
        licence = info.get("license")
        if not isinstance(licence, str) or not licence.strip():
            found.append(f"{name}: no licence in the lockfile")
        elif licence in PERMISSIVE or narrow_ok(licence, name):
            continue
        else:
            found.append(f"{name}: licence {licence} is not allowed")
    return found


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else DEFAULT_LOCK
    try:
        lock = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(f"cannot read {path}: {error}", file=sys.stderr)
        return 2
    found = problems(lock)
    for line in found:
        print(line)
    if found:
        print(f"{len(found)} package(s) need a licence review (docs/web-dependencies.md)")
        return 1
    print(f"licences ok: {len(lock['packages']) - 1} packages")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
