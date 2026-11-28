"""The bot's package imports only what ADR-042 decision 11 allows: ``dispatch``, the standard
library, ``httpx`` and ``cryptography``. So the update diff (ADR-042 appendix) covers all the
first-party code that runs in the process that holds the signing key, and nothing outside
``dispatch/`` (for example ``core/log.py``) is pulled in. ``discord`` is not imported in 4a."""

import ast
import sys
from pathlib import Path

import dispatch.bot

PACKAGE = Path(dispatch.bot.__file__).parent
ALLOWED_THIRD_PARTY = {"httpx", "cryptography"}
ALLOWED_DISPATCH = {"dispatch"}


def imported_modules(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
    return found


def test_the_package_has_files() -> None:
    assert {p.name for p in PACKAGE.glob("*.py")} >= {"core.py", "github.py", "config.py"}


def test_the_bot_imports_only_what_is_allowed() -> None:
    stdlib = set(sys.stdlib_module_names)
    for path in sorted(PACKAGE.glob("*.py")):
        for name in imported_modules(path):
            top = name.split(".")[0]
            ok = top in stdlib or top in ALLOWED_THIRD_PARTY or top in ALLOWED_DISPATCH
            assert ok, f"{path.name} imports {name}"


def test_nothing_imports_discord_yet() -> None:
    for path in PACKAGE.glob("*.py"):
        assert not any(m.split(".")[0] == "discord" for m in imported_modules(path)), path.name


def test_the_bot_never_reads_the_environment_or_the_dispatchers_settings() -> None:
    for path in PACKAGE.glob("*.py"):
        text = path.read_text()
        assert "os.environ" not in text and "getenv" not in text, path.name
        assert "dispatch.config" not in text and "dispatch.github" not in text, path.name
        assert "DISPATCH_" not in text, path.name


def test_importing_the_package_does_not_load_the_discord_library() -> None:
    assert "discord" not in sys.modules
