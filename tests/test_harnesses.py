"""The agent harnesses `nock init` wires: Claude Code always, Codex, Cursor
and Antigravity where the repository or PATH has them, each with its own skills, hooks and
instructions; what init prints; and the hooks answering in each harness's
format."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from nock.harnesses import Harness
from nock.hooks import HookRunner
from nock.primer import MARK_END, MARK_START
from nock.project import Project
from nock.rounds import named
from nock.setup import Installer

from .conftest import git, nock

CODEX_COMMAND = '"$(git rev-parse --show-toplevel)"/.nock/nock hook {event} codex'
CURSOR_COMMAND = '"$(git rev-parse --show-toplevel)"/.nock/nock hook {event} cursor'
ANTIGRAVITY_COMMAND = '"$(git rev-parse --show-toplevel)"/.nock/nock hook {event} antigravity'


def hooks_of(path: Path) -> dict[str, list[str]]:
    """Each event's commands in a hooks file, Cursor's or the others'."""
    hooks = json.loads(path.read_text(encoding="utf-8"))["hooks"]
    return {
        event: [
            command
            for entry in entries
            for command in (
                [hook["command"] for hook in entry["hooks"]]
                if "hooks" in entry
                else [entry["command"]]
            )
        ]
        for event, entries in hooks.items()
    }


def on_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str) -> None:
    directory = tmp_path / "bin"
    directory.mkdir(exist_ok=True)
    # On Windows a command is found by its PATHEXT extension, as npm installs one: `cursor-agent.cmd`.
    stub = directory / (f"{command}.cmd" if sys.platform == "win32" else command)
    stub.write_text("#!/bin/sh\n", encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{directory}{os.pathsep}{os.environ['PATH']}")


def test_only_claude_code_is_wired_where_no_other_harness_is_found(repository: Path) -> None:
    said = Installer(repository).install()
    assert said[0] == "Found agent harnesses: Claude Code."
    assert said[1:3] == ["", "Added:"]
    listed = {line.split()[0] for line in said if line.startswith("  ")}
    assert {
        ".nock/core/",
        ".nock/nock",
        ".nock/context.md",
        "CLAUDE.md",
        ".claude/settings.json",
        ".claude/skills/nock-work/SKILL.md",
        ".claude/agents/nock-toolbox-improve.md",
    } <= listed
    assert not any(path.startswith((".agents", ".codex", ".cursor", "AGENTS")) for path in listed)
    assert "(updated)" not in "\n".join(said), "everything is new"
    assert said[-1].startswith("Next: commit what nock changed")
    for absent in (".agents", ".codex", ".cursor", "AGENTS.md"):
        assert not (repository / absent).exists(), absent
    # nock's own handlers only: no hook after every tool call or at every prompt.
    claude = repository / ".claude" / "settings.json"
    assert hooks_of(claude) == {
        event: [f'"$CLAUDE_PROJECT_DIR"/.nock/nock hook {event}']
        for event in ("PreToolUse", "SessionEnd", "SessionStart", "Stop")
    }
    again = Installer(repository).install()
    assert again[0] == "Found agent harnesses: Claude Code."
    assert again[-2:] == ["", "Nothing changed: nock is set up and wired already."]


def test_codex_found_by_its_directory_gets_its_skill_hooks_and_the_agents_md_section(
    repository: Path,
) -> None:
    (repository / ".codex").mkdir()
    said = Installer(repository).install()
    assert said[0] == "Found agent harnesses: Claude Code, Codex."
    printed = "\n".join(said)
    for path in (".agents/skills/nock-work/SKILL.md", ".codex/hooks.json", "AGENTS.md"):
        assert f"  {path}" in printed, path
    assert "Codex runs a project's hooks once you trust them: `/hooks` in Codex." in printed
    work = (repository / ".claude" / "skills" / "nock-work" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    assert (repository / ".agents" / "skills" / "nock-work" / "SKILL.md").read_text(
        encoding="utf-8"
    ) == work
    assert hooks_of(repository / ".codex" / "hooks.json") == {
        event: [CODEX_COMMAND.format(event=event)] for event in ("SessionStart", "Stop")
    }
    stop = json.loads((repository / ".codex" / "hooks.json").read_text(encoding="utf-8"))["hooks"][
        "Stop"
    ]
    assert stop == [
        {
            "hooks": [
                {"type": "command", "command": CODEX_COMMAND.format(event="Stop"), "timeout": 300}
            ]
        }
    ]
    primer = (repository / ".nock" / "context.md").read_text(encoding="utf-8")
    assert (repository / "AGENTS.md").read_text(
        encoding="utf-8"
    ) == f"{MARK_START}\n{primer.rstrip()}\n{MARK_END}\n"
    assert (repository / "CLAUDE.md").read_text(encoding="utf-8") == "@.nock/context.md\n"
    assert not (repository / ".cursor").exists()


def test_cursor_found_on_path_gets_hooks_and_the_section_but_no_copy_of_a_skill(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    on_path(tmp_path, monkeypatch, "cursor-agent")
    (repository / "AGENTS.md").write_text("# Rules\n\nBe kind.\n", encoding="utf-8")
    said = Installer(repository).install()
    assert said[0] == "Found agent harnesses: Claude Code, Cursor."
    wired = json.loads((repository / ".cursor" / "hooks.json").read_text(encoding="utf-8"))
    assert wired == {
        "version": 1,
        "hooks": {
            event: [{"command": CURSOR_COMMAND.format(event=native), "timeout": 300}]
            for event, native in (("sessionStart", "SessionStart"), ("stop", "Stop"))
        },
    }
    assert not (repository / ".cursor" / "skills").exists()
    assert not (repository / ".agents").exists(), "Cursor reads .claude/skills"
    agents = (repository / "AGENTS.md").read_text(encoding="utf-8")
    assert agents.startswith(f"# Rules\n\nBe kind.\n\n{MARK_START}\n## nock\n")
    assert agents.endswith(f"{MARK_END}\n")
    assert "  AGENTS.md" in "\n".join(said) and "(updated)" in "\n".join(said)
    assert "`/hooks` in Codex" not in "\n".join(said)


def test_antigravity_found_on_path_gets_its_named_hook_the_skill_and_the_section(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    on_path(tmp_path, monkeypatch, "agy")
    hooks = repository / ".agents" / "hooks.json"
    hooks.parent.mkdir()
    logika = {"Stop": [{"type": "command", "command": "logika hook stop antigravity"}]}
    stale = {"Stop": [{"command": ANTIGRAVITY_COMMAND.format(event="PreToolUse")}]}
    hooks.write_text(json.dumps({"logika": logika, "nock": stale}), encoding="utf-8")
    said = Installer(repository).install()
    assert said[0] == "Found agent harnesses: Claude Code, Gemini."
    printed = "\n".join(said)
    for path in (".agents/skills/nock-work/SKILL.md", ".agents/hooks.json", "AGENTS.md"):
        assert f"  {path}" in printed, path
    assert "`/hooks` in Codex" not in printed
    # Each top-level key is a hook; a session start's and a stop's handlers are flat.
    assert json.loads(hooks.read_text(encoding="utf-8")) == {
        "logika": logika,
        "nock": {
            event: [
                {
                    "type": "command",
                    "command": ANTIGRAVITY_COMMAND.format(event=event),
                    "timeout": 300,
                }
            ]
            for event in ("SessionStart", "Stop")
        },
    }
    assert (repository / ".agents" / "skills" / "nock-work" / "SKILL.md").read_text(
        encoding="utf-8"
    ) == (repository / ".claude" / "skills" / "nock-work" / "SKILL.md").read_text(encoding="utf-8")
    assert MARK_START in (repository / "AGENTS.md").read_text(encoding="utf-8")
    assert not (repository / ".codex").exists()
    # Its hooks file finds it without `agy` on PATH, and a re-run changes nothing.
    monkeypatch.setenv("PATH", os.environ["PATH"].split(os.pathsep, 1)[1])
    again = Installer(repository).install()
    assert again[0] == "Found agent harnesses: Claude Code, Gemini."
    assert again[-1] == "Nothing changed: nock is set up and wired already."


def test_codex_and_antigravity_share_one_copy_of_the_skill(repository: Path) -> None:
    (repository / ".codex").mkdir()
    (repository / ".agents").mkdir()
    (repository / ".agents" / "hooks.json").write_text("{}", encoding="utf-8")
    said = Installer(repository).install()
    assert said[0] == "Found agent harnesses: Claude Code, Codex, Gemini."
    skill = ".agents/skills/nock-work/SKILL.md"
    assert [line.split()[0] for line in said if line.startswith("  ")].count(skill) == 1
    assert (repository / skill).is_file()
    again = "\n".join(Installer(repository).install())
    assert (repository / skill).is_file() and "(removed)" not in again


def test_hooks_files_keep_everyone_else_s_entries_and_replace_nock_s(repository: Path) -> None:
    codex = repository / ".codex" / "hooks.json"
    codex.parent.mkdir()
    mine = {"hooks": [{"type": "command", "command": "./mine.sh"}]}
    stale = {"hooks": [{"type": "command", "command": ".nock/nock hook PreToolUse codex"}]}
    codex.write_text(
        json.dumps({"model": "x", "hooks": {"Stop": [mine], "PreToolUse": [stale]}}),
        encoding="utf-8",
    )
    Installer(repository).install()
    wired = json.loads(codex.read_text(encoding="utf-8"))
    assert wired["model"] == "x"
    assert "PreToolUse" not in wired["hooks"], "nock's stale entry is gone, and with it the event"
    assert hooks_of(codex)["Stop"] == ["./mine.sh", CODEX_COMMAND.format(event="Stop")]
    before = codex.read_text(encoding="utf-8")
    again = "\n".join(Installer(repository).install())
    assert codex.read_text(encoding="utf-8") == before and ".codex/hooks.json" not in again


def test_a_project_hook_is_wired_into_codex_but_not_into_cursor_or_antigravity(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (repository / ".codex").mkdir()
    (repository / ".cursor").mkdir()
    on_path(tmp_path, monkeypatch, "agy")
    Installer(repository).install()
    tool = repository / ".nock" / "tools" / "guard.py"
    tool.write_text(
        "import nock\n\n\n@nock.hook('after-tool')\ndef guard(payload):\n    return 'seen'\n",
        encoding="utf-8",
    )
    Installer(repository).install()
    assert hooks_of(repository / ".codex" / "hooks.json")["PostToolUse"] == [
        CODEX_COMMAND.format(event="PostToolUse")
    ]
    assert set(hooks_of(repository / ".cursor" / "hooks.json")) == {"sessionStart", "stop"}
    antigravity = json.loads((repository / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    assert set(antigravity["nock"]) == {"SessionStart", "Stop"}


def test_a_skill_copy_no_harness_found_reads_is_taken_out_unless_edited(repository: Path) -> None:
    (repository / ".codex").mkdir()
    Installer(repository).install()
    skill = repository / ".agents" / "skills" / "nock-work" / "SKILL.md"
    assert skill.is_file()
    shutil.rmtree(repository / ".codex")
    said = "\n".join(Installer(repository).install())
    assert not (repository / ".agents").exists()
    assert ".agents/skills/nock-work/SKILL.md" in said and "(removed)" in said
    skill.parent.mkdir(parents=True)
    skill.write_text("our own version\n", encoding="utf-8")
    Installer(repository).install()
    assert skill.read_text(encoding="utf-8") == "our own version\n"


def test_a_claude_md_importing_agents_md_reads_the_primer_once(repository: Path) -> None:
    (repository / "CLAUDE.md").write_text("@AGENTS.md\n\n@.nock/context.md\n", encoding="utf-8")
    (repository / ".codex").mkdir()
    said = "\n".join(Installer(repository).install())
    assert (repository / "CLAUDE.md").read_text(encoding="utf-8") == "@AGENTS.md\n"
    assert "imports AGENTS.md, which holds the primer" in said
    assert MARK_START in (repository / "AGENTS.md").read_text(encoding="utf-8")
    shutil.rmtree(repository / ".codex")
    Installer(repository).install()
    assert (repository / "CLAUDE.md").read_text(encoding="utf-8") == "@AGENTS.md\n", (
        "AGENTS.md still holds it"
    )


def test_the_agents_md_section_follows_the_committed_settings(repository: Path) -> None:
    (repository / ".codex").mkdir()
    Installer(repository).install()
    agents = repository / "AGENTS.md"
    agents.write_text(agents.read_text(encoding="utf-8") + "\n## Ours\n\nKept.\n", encoding="utf-8")
    config = repository / ".nock" / "shared" / "settings.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace("reminders = true", "reminders = false"),
        encoding="utf-8",
    )
    git(repository, "add", "-A")
    git(repository, "commit", "-qm", "Quiet nock")
    HookRunner(Project.discover(repository), {"session_id": "s1"}, Harness.CODEX).handle(
        "SessionStart"
    )
    text = agents.read_text(encoding="utf-8")
    assert "It stays quiet here" in text and "Consult before you change code" not in text
    assert text.endswith(f"{MARK_END}\n\n## Ours\n\nKept.\n")
    assert text.count(MARK_START) == 1


def test_codex_hears_claude_code_s_format_and_cursor_its_own(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = json.dumps({"session_id": "x1", "cwd": str(project.root)})
    codex = nock(project.root, "hook", "SessionStart", "codex", stdin=payload)
    told = json.loads(codex.stdout)["hookSpecificOutput"]
    assert told["hookEventName"] == "SessionStart"
    assert told["additionalContext"].startswith("nock: due — toolbox.fit;")
    # The line is said once a day: the cursor session hears it as a new day would.
    with project.store.connection() as connection:
        connection.execute("DELETE FROM nudged")
    cursor = nock(
        project.root,
        "hook",
        "SessionStart",
        "cursor",
        stdin=json.dumps({"conversation_id": "c1", "workspace_roots": [str(project.root)]}),
    )
    assert json.loads(cursor.stdout)["additional_context"].startswith("nock: due — toolbox.fit;")
    unknown = nock(project.root, "hook", "SessionStart", "emacs", stdin=payload)
    assert unknown.returncode == 0 and "unknown harness 'emacs'" in unknown.stderr

    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "c2")
    named(project, "toolbox.improve")[0].start()
    stop = {"conversation_id": "c2", "workspace_roots": [str(project.root)], "loop_count": 1}
    assert HookRunner(project, stop, Harness.CURSOR).handle("Stop") is None
    asked = HookRunner(project, {**stop, "loop_count": 0}, Harness.CURSOR).handle("Stop")
    assert asked is not None and set(asked) == {"followup_message"}
    assert "toolbox.improve" in asked["followup_message"]


def test_antigravity_hears_its_own_format(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = nock(
        project.root,
        "hook",
        "SessionStart",
        "antigravity",
        stdin=json.dumps(
            {
                "conversationId": "a1",
                "workspacePaths": [str(project.root)],
                "hookEventName": "SessionStart",
            }
        ),
    )
    told = json.loads(started.stdout)
    assert set(told) == {"injectSteps"}, "its answers are parsed strictly: no other key"
    [step] = told["injectSteps"]
    assert step["systemMessage"]["systemMessage"].startswith("nock: due — toolbox.fit;")

    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "a2")
    named(project, "toolbox.improve")[0].start()
    stop = {
        "conversationId": "a2",
        "hookEventName": "Stop",
        "cwd": str(project.root),
        "executionNum": 1,
        "terminationReason": "NO_TOOL_CALL",
        "continuationActive": True,
    }
    assert HookRunner(project, stop, Harness.ANTIGRAVITY).handle("Stop") is None
    asked = HookRunner(project, {**stop, "continuationActive": False}, Harness.ANTIGRAVITY).handle(
        "Stop"
    )
    assert asked is not None and asked["decision"] == "continue"
    assert set(asked) == {"decision", "reason"} and "toolbox.improve" in asked["reason"]
