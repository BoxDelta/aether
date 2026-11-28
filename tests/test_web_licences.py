"""scripts/web_licences.py (#243): the npm licence check, run by Sentinel."""

import json
import subprocess
import sys
from pathlib import Path

from scripts import web_licences

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "web_licences.py"


def lock(**packages: str | None) -> dict[str, object]:
    entries: dict[str, object] = {"": {"name": "aether-web"}}
    for name, licence in packages.items():
        entry: dict[str, object] = {"version": "1.0.0"}
        if licence is not None:
            entry["license"] = licence
        entries[f"node_modules/{name.replace('__', '/')}"] = entry
    return {"packages": entries}


def test_the_committed_lockfile_passes() -> None:
    result = web_licences.problems(json.loads((REPO / "web/package-lock.json").read_text()))
    assert result == []


def test_permissive_licences_pass() -> None:
    packages = {f"p{i}": lic for i, lic in enumerate(sorted(web_licences.PERMISSIVE))}
    assert web_licences.problems(lock(**packages)) == []


def test_a_copyleft_licence_is_listed() -> None:
    result = web_licences.problems(lock(fine="MIT", bad="GPL-3.0-only", worse="AGPL-3.0-or-later"))
    assert result == [
        "bad: licence GPL-3.0-only is not allowed",
        "worse: licence AGPL-3.0-or-later is not allowed",
    ]


def test_a_missing_or_blank_licence_is_listed() -> None:
    result = web_licences.problems(lock(none=None, blank="  "))
    assert result == ["blank: no licence in the lockfile", "none: no licence in the lockfile"]


def test_a_dual_licence_expression_is_not_guessed() -> None:
    assert web_licences.problems(lock(dual="(MIT OR GPL-3.0)")) == [
        "dual: licence (MIT OR GPL-3.0) is not allowed"
    ]


def test_narrow_licences_are_only_for_their_packages() -> None:
    ok = lock(**{"@fontsource__inter": "OFL-1.1", "lightningcss-linux-x64-gnu": "MPL-2.0"})
    assert web_licences.problems(ok) == []

    bad = lock(**{"some-font": "OFL-1.1", "other-mpl": "MPL-2.0", "data": "CC-BY-4.0"})
    assert web_licences.problems(bad) == [
        "data: licence CC-BY-4.0 is not allowed",
        "other-mpl: licence MPL-2.0 is not allowed",
        "some-font: licence OFL-1.1 is not allowed",
    ]


def test_a_nested_package_is_named_by_its_innermost_part() -> None:
    nested = {"packages": {"": {}, "node_modules/a/node_modules/b": {"license": "GPL-2.0"}}}
    assert web_licences.problems(nested) == ["b: licence GPL-2.0 is not allowed"]


def test_an_empty_lockfile_is_a_problem_not_a_pass() -> None:
    assert web_licences.problems({"packages": {}}) == ["the lockfile has no packages"]
    assert web_licences.problems({}) == ["the lockfile has no packages"]


def run(path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-I", str(SCRIPT), str(path)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_the_script_exit_codes(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    good.write_text(json.dumps(lock(a="MIT")))
    assert run(good).returncode == 0

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(lock(a="GPL-3.0-only")))
    result = run(bad)
    assert result.returncode == 1 and "a: licence GPL-3.0-only is not allowed" in result.stdout

    assert run(tmp_path / "missing.json").returncode == 2
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    assert run(broken).returncode == 2


def test_lookalike_names_do_not_get_the_narrow_licences() -> None:
    names = {
        "lightningcss-evil": "MPL-2.0",
        "lightningcss-linux": "MPL-2.0",
        "lightningcss-plan9-x64": "MPL-2.0",
        "@fontsource__inter-anything": "OFL-1.1",
        "caniuse-lite-x": "CC-BY-4.0",
    }
    result = web_licences.problems(lock(**names))
    assert len(result) == len(names)


def test_the_real_platform_builds_pass() -> None:
    names = [
        "lightningcss-linux-x64-gnu",
        "lightningcss-linux-arm-gnueabihf",
        "lightningcss-win32-x64-msvc",
        "lightningcss-darwin-arm64",
        "lightningcss-freebsd-x64",
        "lightningcss-android-arm64",
    ]
    assert web_licences.problems(lock(**{n: "MPL-2.0" for n in names})) == []


def test_a_non_object_lockfile_entry_is_a_problem() -> None:
    odd: dict[str, object] = {"packages": {"": {}, "node_modules/weird": "not an object"}}
    assert web_licences.problems(odd) == ["weird: the lockfile entry is not an object"]
