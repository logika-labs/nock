from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import tomllib
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from nock.hooks import HookRunner
from nock.project import Project
from nock.releases import NAME, VERSION, Updates, parsed
from nock.setup import PACKAGE, Installer, Upgrader, core_files

from .conftest import LAUNCHER, git, nock, write_tool


def test_init_is_idempotent_and_keeps_the_project_s_settings(repository: Path) -> None:
    settings = repository / ".claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text(
        json.dumps(
            {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mine"}]}]}, "model": "x"}
        ),
        encoding="utf-8",
    )
    (repository / "CLAUDE.md").write_text("# Rules\n\nBe kind.\n", encoding="utf-8")
    Installer(repository).install()
    wired = json.loads(settings.read_text(encoding="utf-8"))
    assert wired["model"] == "x"
    commands = [hook["command"] for entry in wired["hooks"]["Stop"] for hook in entry["hooks"]]
    assert commands == ["mine", '"$CLAUDE_PROJECT_DIR"/.nock/nock hook Stop']
    started = [
        hook["command"] for entry in wired["hooks"]["SessionStart"] for hook in entry["hooks"]
    ]
    assert started == ['"$CLAUDE_PROJECT_DIR"/.nock/nock hook SessionStart']
    assert (repository / "CLAUDE.md").read_text(
        encoding="utf-8"
    ) == "# Rules\n\nBe kind.\n\n@.nock/context.md\n"
    shutil.rmtree(repository / ".nock" / "core")
    Installer(repository).install()
    again = json.loads(settings.read_text(encoding="utf-8"))
    assert again == wired
    assert (repository / "CLAUDE.md").read_text(encoding="utf-8").count("@.nock/context.md") == 1


def test_the_vendored_shim_runs_the_project_s_own_copy(project: Project) -> None:
    marker = project.root / ".nock" / "core" / "nock" / "builtin.py"
    marker.write_text(
        marker.read_text(encoding="utf-8").replace(
            '"""nock\'s documentation', '"""VENDORED nock\'s documentation'
        ),
        encoding="utf-8",
    )
    result = subprocess.run(
        [str(project.root / LAUNCHER)],
        cwd=project.root,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    assert "— VENDORED nock's documentation" in result.stdout


def test_nock_source_runs_nock_from_a_checkout_instead(project: Project, tmp_path: Path) -> None:
    source = tmp_path / "checkout" / "src"
    shutil.copytree(project.root / ".nock" / "core" / "nock", source / "nock")
    marker = source / "nock" / "builtin.py"
    marker.write_text(
        marker.read_text(encoding="utf-8").replace(
            '"""nock\'s documentation', '"""CHECKOUT nock\'s documentation'
        ),
        encoding="utf-8",
    )
    result = subprocess.run(
        [str(project.root / LAUNCHER)],
        cwd=project.root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "NOCK_SOURCE": str(source)},
    )
    assert result.returncode == 0, result.stderr
    assert "— CHECKOUT nock's documentation" in result.stdout
    vendored = subprocess.run(
        [str(project.root / LAUNCHER)],
        cwd=project.root,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert "CHECKOUT" not in vendored.stdout


def checkout_of(project: Project, tmp_path: Path) -> Path:
    """A checkout's src/ for NOCK_SOURCE, a copy of the vendored core."""
    source = tmp_path / "checkout" / "src"
    shutil.copytree(project.root / ".nock" / "core" / "nock", source / "nock")
    return source


def test_init_from_a_checkout_rewires_and_keeps_the_vendored_core(
    project: Project, tmp_path: Path
) -> None:
    source = checkout_of(project, tmp_path)
    ours = project.root / ".nock" / "core" / "nock" / "utils.py"
    # LF, as the core is written: Windows' text mode would make every line differ from the base.
    ours.write_text(
        ours.read_text(encoding="utf-8") + "\n\ndef local_helper() -> int:\n    return 1\n",
        encoding="utf-8",
        newline="\n",
    )
    vendored = core_files(ours.parent)
    skill = project.root / ".claude" / "skills" / "nock-work" / "SKILL.md"
    skill.unlink()
    result = subprocess.run(
        [str(project.root / LAUNCHER), "init"],
        cwd=project.root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "NOCK_PYTHON": sys.executable, "NOCK_SOURCE": str(source)},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "kept the vendored core (.nock/core/)" in result.stdout
    assert "`nock upgrade` updates the core" in result.stdout
    assert core_files(ours.parent) == vendored
    assert skill.is_file()


def test_upgrade_from_a_checkout_rewires_with_the_new_core(
    project: Project, tmp_path: Path
) -> None:
    index = Index()
    base = core_files(PACKAGE)
    index.releases[VERSION] = base
    theirs = dict(base)
    theirs["briefs/nock-work/SKILL.md"] = base["briefs/nock-work/SKILL.md"] + b"\nUPSTREAM\n"
    index.releases["9.0.0"] = theirs
    use(project, index, check=False)
    source = checkout_of(project, tmp_path)
    result = subprocess.run(
        [str(project.root / LAUNCHER), "upgrade"],
        cwd=project.root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "NOCK_PYTHON": sys.executable, "NOCK_SOURCE": str(source)},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "kept the vendored core" not in result.stdout
    version = json.loads(
        (project.root / ".nock" / "core" / "VERSION.json").read_text(encoding="utf-8")
    )
    assert version["version"] == "9.0.0"
    skill = project.root / ".claude" / "skills" / "nock-work" / "SKILL.md"
    assert skill.read_text(encoding="utf-8").rstrip().endswith("UPSTREAM")
    index.server.shutdown()


def test_upgrade_merges_upstream_into_a_locally_edited_core(
    project: Project, tmp_path: Path
) -> None:
    upstream = tmp_path / "upstream"
    shutil.copytree(
        PACKAGE, upstream / "src" / "nock", ignore=shutil.ignore_patterns("__pycache__")
    )
    (upstream / "pyproject.toml").write_text('version = "0.2.0"\n', encoding="utf-8")
    git(upstream, "init", "-q", "-b", "main")
    git(upstream, "add", "-A")
    git(upstream, "commit", "-qm", "base")
    base = git(upstream, "rev-parse", "HEAD")
    core = project.root / ".nock" / "core"
    shutil.rmtree(core / "nock")
    shutil.copytree(upstream / "src" / "nock", core / "nock")
    (core / "VERSION.json").write_text(
        json.dumps({"version": "0.1.0", "source": str(upstream), "commit": base}), encoding="utf-8"
    )
    ours = core / "nock" / "utils.py"
    # LF, as the core is written: Windows' text mode would make every line differ from the base.
    ours.write_text(
        ours.read_text(encoding="utf-8") + "\n\ndef local_helper() -> int:\n    return 1\n",
        encoding="utf-8",
        newline="\n",
    )
    theirs = upstream / "src" / "nock" / "utils.py"
    theirs.write_text(
        '"""Upstream changed the docstring."""\n'
        + theirs.read_text(encoding="utf-8").split("\n", 1)[1],
        encoding="utf-8",
        newline="\n",
    )
    (upstream / "src" / "nock" / "new_module.py").write_text("VALUE = 2\n", encoding="utf-8")
    git(upstream, "add", "-A")
    git(upstream, "commit", "-qm", "next")
    report = Upgrader(project).upgrade()
    assert not report.conflicts
    merged = ours.read_text(encoding="utf-8")
    assert merged.startswith('"""Upstream changed the docstring."""') and "local_helper" in merged
    assert (core / "nock" / "new_module.py").read_text(encoding="utf-8") == "VALUE = 2\n"
    assert json.loads((core / "VERSION.json").read_text(encoding="utf-8"))["version"] == "0.2.0"


class Index:
    """A stand-in for PyPI's JSON API: releases by version, each a wheel of
    the `nock` package."""

    def __init__(self) -> None:
        self.releases: dict[str, dict[str, bytes]] = {}
        self.asked = 0
        index = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                index.asked += 1
                parts = self.path.strip("/").split("/")
                if parts[-1].endswith(".whl"):
                    body = index.wheel(parts[-1].split("-")[1])
                elif parts == ["json"]:
                    body = json.dumps(index.release(max(index.releases, key=parsed))).encode()
                elif len(parts) == 2 and parts[0] in index.releases:
                    body = json.dumps(index.release(parts[0])).encode()
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *arguments: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def release(self, version: str) -> dict[str, object]:
        wheel = f"{self.url}/files/nock-{version}-py3-none-any.whl"
        return {
            "info": {"version": version},
            "urls": [{"packagetype": "bdist_wheel", "url": wheel}],
        }

    def wheel(self, version: str) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for name, content in self.releases[version].items():
                archive.writestr(f"nock/{name}", content)
            archive.writestr(f"nock-{version}.dist-info/METADATA", "Name: nock\n")
        return buffer.getvalue()


def use(project: Project, index: Index, check: bool, auto: bool = False) -> None:
    local = project.root / ".nock" / "local" / "config.toml"
    text = re.sub(r"\[upgrade\]\n(?:[^\[\n].*\n)*", "", local.read_text(encoding="utf-8"))
    local.write_text(
        text + f"[upgrade]\ncheck = {str(check).lower()}\nauto = {str(auto).lower()}\n"
        f'index = "{index.url}"\n',
        encoding="utf-8",
    )


def test_upgrade_merges_the_latest_release_from_pypi_and_rewires(project: Project) -> None:
    index = Index()
    base = core_files(PACKAGE)
    index.releases[VERSION] = base
    theirs = dict(base)
    theirs["utils.py"] = (
        b'"""Upstream changed the docstring."""\n' + base["utils.py"].split(b"\n", 1)[1]
    )
    theirs["new_module.py"] = b"VALUE = 2\n"
    index.releases["9.0.0"] = theirs
    use(project, index, check=False)
    ours = project.root / ".nock" / "core" / "nock" / "utils.py"
    # LF, as the core is written: Windows' text mode would make every line differ from the base.
    ours.write_text(
        ours.read_text(encoding="utf-8") + "\n\ndef local_helper() -> int:\n    return 1\n",
        encoding="utf-8",
        newline="\n",
    )
    (project.root / ".claude" / "skills" / "nock-work" / "SKILL.md").unlink()
    result = nock(project.root, "upgrade")
    assert result.returncode == 0, result.stdout + result.stderr
    merged = ours.read_text(encoding="utf-8")
    assert merged.startswith('"""Upstream changed the docstring."""') and "local_helper" in merged
    assert (ours.parent / "new_module.py").read_text(encoding="utf-8") == "VALUE = 2\n"
    version = json.loads(
        (project.root / ".nock" / "core" / "VERSION.json").read_text(encoding="utf-8")
    )
    assert version == {"version": "9.0.0", "source": "pypi", "commit": None}
    assert (project.root / ".claude" / "skills" / "nock-work" / "SKILL.md").is_file()
    index.server.shutdown()


def test_status_says_when_a_newer_nock_is_out_looking_once_a_day(project: Project) -> None:
    index = Index()
    index.releases[VERSION] = {}
    use(project, index, check=True)
    assert json.loads(nock(project.root, "status", "--json").stdout)["newer_nock"] is None
    index.releases["9.0.0"] = {}
    asked = index.asked
    assert json.loads(nock(project.root, "status", "--json").stdout)["newer_nock"] is None
    assert index.asked == asked
    Updates(project).cache.unlink()
    assert json.loads(nock(project.root, "status", "--json").stdout)["newer_nock"] == "9.0.0"
    # A session start says only the rounds due.
    start = HookRunner(project, {"session_id": "s1"}).handle("SessionStart")
    assert start is not None and "is out" not in json.dumps(start)
    use(project, index, check=False)
    assert json.loads(nock(project.root, "status", "--json").stdout)["newer_nock"] is None
    index.server.shutdown()


def test_a_session_start_upgrades_nock_by_itself_when_the_merge_is_clean(
    project: Project,
) -> None:
    index = Index()
    base = core_files(PACKAGE)
    index.releases[VERSION] = base
    theirs = dict(base)
    theirs["utils.py"] = b'"""Upstream changed it."""\n' + base["utils.py"].split(b"\n", 1)[1]
    index.releases["9.0.0"] = theirs
    use(project, index, check=True, auto=True)
    ours = project.root / ".nock" / "core" / "nock" / "utils.py"
    ours.write_text(
        '"""A local edit, in the way."""\n' + ours.read_text(encoding="utf-8").split("\n", 1)[1],
        encoding="utf-8",
    )
    conflicted = ours.read_text(encoding="utf-8")

    def start(session: str) -> str:
        begun = HookRunner(project, {"session_id": session}).handle("SessionStart") or {}
        return begun.get("systemMessage", "")

    said = start("s1")
    assert ours.read_text(encoding="utf-8") == conflicted and "upgraded itself" not in said
    assert "is out" not in said
    asked = index.asked
    assert "upgraded itself" not in start("s2") and index.asked == asked

    ours.write_bytes(base["utils.py"])
    Updates(project).cache.unlink()
    said = start("s3")
    assert f"nock: upgraded itself to 9.0.0 (from {VERSION}), a clean merge" in said
    assert ours.read_text(encoding="utf-8").startswith('"""Upstream changed it."""')
    version = json.loads(
        (project.root / ".nock" / "core" / "VERSION.json").read_text(encoding="utf-8")
    )
    assert version["version"] == "9.0.0" and Updates(project).newer() is None
    index.server.shutdown()


def test_with_auto_off_a_session_start_upgrades_nothing(project: Project) -> None:
    index = Index()
    index.releases[VERSION] = core_files(PACKAGE)
    index.releases["9.0.0"] = core_files(PACKAGE)
    use(project, index, check=True, auto=False)
    begun = HookRunner(project, {"session_id": "s1"}).handle("SessionStart") or {}
    assert "upgraded itself" not in begun.get("systemMessage", "")
    assert json.loads(nock(project.root, "status", "--json").stdout)["newer_nock"] == "9.0.0"
    version = json.loads(
        (project.root / ".nock" / "core" / "VERSION.json").read_text(encoding="utf-8")
    )
    assert version["version"] == VERSION
    index.server.shutdown()


def test_the_version_is_the_package_s() -> None:
    pyproject = tomllib.loads(
        (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert pyproject["project"]["version"] == VERSION and pyproject["project"]["name"] == NAME


# nock's own commands that need the owner's word: re-wiring the permissions,
# fetching code, sending a summary or a report out.
OWN_ASKED = [
    "Bash(.nock/nock share:*)",
    "Bash(.nock/nock report:*)",
    "Bash(.nock/nock init:*)",
    "Bash(.nock/nock upgrade:*)",
]
OWNER_TOOLS = '''\
import nock


@nock.command(confirm=True)
def deploy(host: str) -> str:
    """Deploy to a live box."""
    return f"deployed to {host}"


@nock.command(confirm=True, group="release")
def publish() -> None:
    """Publish the packages."""
'''


def test_a_command_that_needs_the_owner_s_word_is_asked_for_in_claude_code(
    project: Project,
) -> None:
    settings = project.root / ".claude" / "settings.json"
    write_tool(project, "owner", OWNER_TOOLS)
    unwired = nock(project.root, "check", "nock-wiring")
    assert unwired.returncode == 1
    assert "`deploy` needs the owner's word" in unwired.stdout
    assert nock(project.root, "init").returncode == 0
    permissions = json.loads(settings.read_text(encoding="utf-8"))["permissions"]
    assert permissions["ask"] == [
        *OWN_ASKED,
        "Bash(.nock/nock deploy:*)",
        "Bash(.nock/nock release publish:*)",
    ]
    assert not {*permissions["ask"]} & {*permissions["allow"]}
    assert nock(project.root, "check", "nock-wiring").returncode == 0
    listed = nock(project.root).stdout
    assert "deploy HOST — Deploy to a live box (asks the owner)" in listed
    assert nock(project.root, "deploy", "box-1").stdout == "deployed to box-1\n"
    (project.root / ".nock" / "tools" / "owner.py").unlink()
    assert nock(project.root, "init").returncode == 0
    assert json.loads(settings.read_text(encoding="utf-8"))["permissions"]["ask"] == OWN_ASKED


def test_with_confirm_allowed_init_allows_the_owner_s_commands_and_asks_for_none(
    project: Project,
) -> None:
    settings = project.root / ".claude" / "settings.json"
    config = project.root / ".nock" / "config.toml"
    write_tool(project, "owner", OWNER_TOOLS)
    assert nock(project.root, "init").returncode == 0
    assert 'confirm = "ask"' in config.read_text(encoding="utf-8")
    config.write_text(
        config.read_text(encoding="utf-8").replace('confirm = "ask"', 'confirm = "allow"'),
        encoding="utf-8",
    )
    stale = nock(project.root, "check", "nock-wiring")
    assert stale.returncode == 1
    assert 'Claude Code asks before `deploy` although `permissions.confirm` is "allow"' in (
        stale.stdout
    )
    assert nock(project.root, "init").returncode == 0
    permissions = json.loads(settings.read_text(encoding="utf-8"))["permissions"]
    assert "ask" not in permissions
    assert {
        *OWN_ASKED,
        "Bash(.nock/nock deploy:*)",
        "Bash(.nock/nock release publish:*)",
    } <= {*permissions["allow"]}
    assert "Bash(.nock/nock run:*)" not in permissions["allow"]
    assert nock(project.root, "check", "nock-wiring").returncode == 0
    listed = nock(project.root).stdout
    assert (
        "deploy HOST — Deploy to a live box (only when the owner's request calls for it)" in listed
    )
    assert "asks the owner" not in listed
    config.write_text(
        config.read_text(encoding="utf-8").replace('confirm = "allow"', 'confirm = "ask"'),
        encoding="utf-8",
    )
    assert nock(project.root, "init").returncode == 0
    permissions = json.loads(settings.read_text(encoding="utf-8"))["permissions"]
    assert permissions["ask"] == [
        *OWN_ASKED,
        "Bash(.nock/nock deploy:*)",
        "Bash(.nock/nock release publish:*)",
    ]
    assert not {*permissions["ask"]} & {*permissions["allow"]}


def test_an_unknown_confirm_setting_is_refused(project: Project) -> None:
    config = project.root / ".nock" / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace('confirm = "ask"', 'confirm = "never"'),
        encoding="utf-8",
    )
    refused = nock(project.root, "init")
    assert refused.returncode == 42
    assert 'permissions.confirm is \'never\'; it is "ask" or "allow"' in refused.stderr


def test_init_in_a_worktree_installs_there_and_leaves_the_main_checkout_alone(
    repository: Path,
) -> None:
    worktree = repository.with_name("feature")
    git(repository, "worktree", "add", "-q", "-b", "feature", str(worktree))
    Installer(worktree).install()
    assert (worktree / ".nock" / "nock").is_file()
    assert (worktree / ".claude" / "settings.json").is_file()
    assert "@.nock/context.md" in (worktree / "CLAUDE.md").read_text(encoding="utf-8")
    assert not (repository / ".nock").exists()
    assert not (repository / ".claude").exists()
    assert git(repository, "status", "--porcelain") == ""


def test_init_writes_a_shim_for_windows_and_keeps_each_shim_s_line_endings(
    repository: Path,
) -> None:
    Installer(repository).install()
    shim, windows = repository / ".nock" / "nock", repository / ".nock" / "nock.cmd"
    assert b"\r" not in shim.read_bytes()
    assert windows.read_bytes().count(b"\r\n") == windows.read_bytes().count(b"\n") > 0
    endings = git(
        repository, "check-attr", "eol", ".nock/nock", ".nock/nock.cmd", ".nock/core/nock/cli.py"
    )
    assert endings.splitlines() == [
        ".nock/nock: eol: lf",
        ".nock/nock.cmd: eol: crlf",
        ".nock/core/nock/cli.py: eol: lf",
    ]
    again = "\n".join(Installer(repository).install())
    assert "nock.cmd" not in again and ".gitattributes" not in again


def test_nock_python_picks_the_interpreter_the_shim_runs(repository: Path, tmp_path: Path) -> None:
    Installer(repository).install()
    # A stand-in interpreter that says how it was called; cmd's variables ignore case, so the
    # Windows shim's own must not be NOCK_PYTHON's.
    if sys.platform == "win32":
        picked = tmp_path / "picked.cmd"
        picked.write_text("@echo picked %*\r\n", encoding="utf-8")
    else:
        picked = tmp_path / "picked"
        picked.write_text('#!/bin/sh\necho picked "$@"\n', encoding="utf-8")
        picked.chmod(0o755)
    result = subprocess.run(
        [str(repository / LAUNCHER), "status"],
        cwd=repository,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "NOCK_PYTHON": str(picked)},
    )
    assert result.stdout.strip() == "picked -m nock status", result.stderr
