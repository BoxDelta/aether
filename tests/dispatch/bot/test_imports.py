"""The bot's package imports only what ADR-042 decision 11 allows: ``dispatch``, the standard
library, ``httpx`` and ``cryptography``. The check follows first-party imports all the way
down, so a ``dispatch`` module that pulled in ``core`` (for example ``core/log.py``) or
anything else outside the allowed set would fail it too: the update diff in the ADR covers
all the first-party code that runs in the process that holds the signing key.
``discord`` is not imported in 4a."""

import ast
import subprocess
import sys
from pathlib import Path

import dispatch
import dispatch.bot

ROOT = Path(dispatch.__file__).parent
BOT = Path(dispatch.bot.__file__).parent
ALLOWED_THIRD_PARTY = {"httpx", "cryptography"}
# The one module that may import the Discord library (ADR-042 decision 12: a thin layer).
DISCORD_LAYER = "discord_app.py"
STDLIB = set(sys.stdlib_module_names)


def imports_of(path: Path) -> set[str]:
    """Every module a file imports, at any depth (functions, ``if TYPE_CHECKING``)."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path.name}: a relative import"
            if node.module:
                found.add(node.module)
                found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def first_party_file(module: str) -> Path | None:
    """The file of a ``dispatch`` module or package, or None when it is not one."""
    parts = module.split(".")
    if parts[0] != "dispatch":
        return None
    base = ROOT.joinpath(*parts[1:])
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


def closure() -> set[Path]:
    """Every first-party file reachable from the bot package."""
    seen: set[Path] = set()
    todo = list(BOT.rglob("*.py"))
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        for name in imports_of(path):
            target = first_party_file(name)
            if target is not None and target not in seen:
                todo.append(target)
    return seen


def test_the_closure_is_found() -> None:
    files = closure()
    assert {p.name for p in files} >= {"core.py", "github.py", "config.py", "proof.py"}
    assert BOT / "github.py" in files and ROOT / "github.py" not in files  # the bot's own
    assert ROOT / "__main__.py" not in files and ROOT / "config.py" not in files


def test_everything_reachable_imports_only_what_is_allowed() -> None:
    for path in sorted(closure()):
        for name in imports_of(path):
            top = name.split(".")[0]
            discord_ok = top == "discord" and path.name == DISCORD_LAYER and path.parent == BOT
            ok = top in STDLIB or top in ALLOWED_THIRD_PARTY or top == "dispatch" or discord_ok
            assert ok, f"{path.relative_to(ROOT.parent)} imports {name}"


def test_nothing_reachable_imports_the_dispatchers_own_modules() -> None:
    """Only ``proof`` and the bot package: not the dispatcher's settings, GitHub or run code."""
    allowed = {"dispatch", "dispatch.proof", "dispatch.bot"}
    for path in closure():
        for name in imports_of(path):
            if name.split(".")[0] == "dispatch" and not name.startswith("dispatch.bot"):
                assert name in allowed, f"{path.relative_to(ROOT.parent)} imports {name}"


def test_no_environment_and_no_dispatcher_settings_anywhere_in_the_closure() -> None:
    for path in closure():
        tree = ast.parse(path.read_text())
        source = path.read_text()
        assert "getenv" not in source and "DISPATCH_" not in source, path.name
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "environ":
                raise AssertionError(f"{path.name} reads os.environ")
            if isinstance(node, ast.ImportFrom) and any(a.name == "environ" for a in node.names):
                raise AssertionError(f"{path.name} imports environ")


def test_only_the_discord_layer_imports_discord() -> None:
    for path in closure():
        imports_discord = any(n.split(".")[0] == "discord" for n in imports_of(path))
        assert imports_discord == (path == BOT / DISCORD_LAYER), path.name


def test_everything_but_the_discord_layer_loads_without_discord() -> None:
    """Fresh interpreter: the core, the service and the command module never pull in `discord`."""
    code = (
        "import sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import dispatch.bot.core, dispatch.bot.config, dispatch.bot.github\n"
        "import dispatch.bot.log, dispatch.bot.state, dispatch.bot.command\n"
        "import dispatch.bot.service\n"
        "assert 'discord' not in sys.modules\n"
        "print('ok')\n"
    )
    run = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-I", "-c", code, str(ROOT.parent)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert (run.returncode, run.stdout.strip()) == (0, "ok"), run.stderr
