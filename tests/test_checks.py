"""Checks: one verdict that says whether the code or the machine is wrong."""

from __future__ import annotations

from pathlib import Path

from nock.checks import Checks, Outcome
from nock.project import Project

from .conftest import git, nock, write_tool


def configure(project: Project, text: str) -> None:
    path = project.root / ".nock" / "config.toml"
    path.write_text(path.read_text(encoding="utf-8") + "\n" + text, encoding="utf-8")
    git(project.root, "commit", "-qam", "configure")
    project.__dict__.pop("configuration", None)


def test_a_failing_command_is_the_code_and_a_missing_tool_is_the_machine(project: Project) -> None:
    configure(
        project,
        '[checks.lint]\ncommand = "echo bad style; exit 1"\n[checks.types]\ncommand = "definitely-not-a-tool-xyz"\n',
    )
    verdict = Checks(project).run()
    assert verdict.results["lint"].outcome is Outcome.FAILED
    assert verdict.results["types"].outcome is Outcome.BROKEN
    assert verdict.exit_code == 42
    assert Checks(project).run(["lint"]).exit_code == 1
    result = nock(project.root, "check", "lint")
    assert result.returncode == 1 and result.stdout == "lint: bad style\n"


def test_check_prints_nothing_when_everything_passes(project: Project) -> None:
    configure(project, '[checks.ok]\ncommand = "echo fine"\n')
    result = nock(project.root, "check", "--all")
    assert result.returncode == 0 and result.stdout == "" and result.stderr == ""


CHAINS = """
[checks.format]
command = "sleep 2; echo format >> order.log"
chain = "rust"

[checks.lint]
command = "echo lint >> order.log; exit 1"
chain = "rust"

[checks.tests]
command = "echo tests >> order.log"
chain = "rust"

[checks.web]
command = "touch web.started; {meet_types}; echo web >> order.log"

[checks.types]
command = "touch types.started; {meet_web}; echo types >> order.log"
""".format(
    # Each check side by side waits for the other to have started, for a minute at most: run one
    # after the other, the first logs that it ran alone.
    **{
        f"meet_{other}": f"i=0; until [ -e {other}.started ] || [ $i -ge 600 ]; do sleep 0.1; i=$((i+1)); done; "
        f"[ -e {other}.started ] || echo alone >> order.log"
        for other in ("web", "types")
    }
)


def test_chains_run_in_order_and_side_by_side(project: Project) -> None:
    configure(project, CHAINS)
    result = nock(project.root, "check", "rust", "web", "types")
    assert result.returncode == 1 and result.stdout == "lint: exited 1, printing nothing\n"
    order = (project.root / "order.log").read_text(encoding="utf-8").split()
    assert [step for step in order if step in ("format", "lint", "tests")] == [
        "format",
        "lint",
        "tests",
    ]
    assert "alone" not in order, "the chains ran one after another"
    assert sorted(order) == ["format", "lint", "tests", "types", "web"]


def test_a_chain_or_a_check_can_be_named(project: Project) -> None:
    configure(project, CHAINS)
    (project.root / "order.log").unlink(missing_ok=True)
    assert nock(project.root, "check", "tests").returncode == 0
    assert (project.root / "order.log").read_text(encoding="utf-8").split() == ["tests"]
    missing = nock(project.root, "check", "rusty")
    assert missing.returncode == 44 and "chains: rust" in missing.stderr


AFFECTED = """
[checks.api]
command = "echo api >> ran.log; exit 1"
paths = ["api/**"]

[checks.web]
command = "echo web >> ran.log"
paths = ["web/**"]
"""


def test_check_runs_what_the_changes_affect_and_all_runs_every_one(project: Project) -> None:
    with (project.root / ".gitignore").open("a", encoding="utf-8") as ignore:
        ignore.write("ran.log\n")
    git(project.root, "add", ".gitignore")
    configure(project, AFFECTED)
    ran = project.root / "ran.log"

    def checked(*arguments: str) -> tuple[int, list[str]]:
        ran.unlink(missing_ok=True)
        code = nock(project.root, "check", *arguments).returncode
        return code, sorted(ran.read_text(encoding="utf-8").split()) if ran.exists() else []

    assert checked() == (0, []), "a clean main has nothing to check"
    (project.root / "web").mkdir()
    (project.root / "web" / "page.html").write_text("<p>hi</p>\n", encoding="utf-8")
    assert checked() == (0, ["web"])
    assert checked("--all") == (1, ["api", "web"])
    assert checked("api") == (1, ["api"]), "a named check runs whatever changed"
    assert nock(project.root, "check", "--changed").returncode == 40


def test_a_check_returns_problems_and_asks_for_fixtures(project: Project) -> None:
    write_tool(
        project,
        "rules",
        "import nock\n\n"
        "@nock.check\ndef no_todos(root, changed):\n    '''No TODO in changed files.'''\n"
        "    return [nock.Problem('a TODO', path, 1) for path in changed"
        " if path.endswith('.txt') and 'TODO' in (root / path).read_text(encoding='utf-8')]\n",
    )
    assert nock(project.root, "check", "no-todos").returncode == 0
    (project.root / "notes.txt").write_text("TODO later\n", encoding="utf-8")
    result = nock(project.root, "check", "no-todos")
    assert result.returncode == 1 and result.stdout == "no-todos: notes.txt:1: a TODO\n"


def test_examples_are_run_so_a_broken_tool_fails_the_gate(project: Project) -> None:
    write_tool(
        project,
        "db",
        "import nock\n\n"
        "@nock.command(examples=['', '--table users'])\ndef rows(*, table: str = 'all') -> str:\n"
        "    '''Count rows.'''\n"
        "    if table == 'users':\n        raise nock.PreconditionError('the database is gone')\n"
        "    return '3'\n",
    )
    result = nock(project.root, "check", "nock-tools")
    assert result.returncode == 1
    assert "`rows --table users` (.nock/tools/db.py) exited 42" in result.stdout
    assert "the database is gone" in result.stdout
    assert project.store.rows("SELECT tool FROM calls WHERE tool = 'rows'") == []


def release_tool(project: Project, examples: list[str]) -> Path:
    """A `confirm=True` tool whose run leaves a marker file; the marker's path."""
    marker = project.root / "released"
    write_tool(
        project,
        "release",
        "import nock\nfrom pathlib import Path\n\n"
        f"@nock.command(confirm=True, examples={examples!r})\n"
        "def release(version: str = 'next', *, push: bool = False) -> str:\n"
        "    '''Tag and push a release.'''\n"
        f"    Path({str(marker)!r}).write_text(version, encoding='utf-8')\n"
        "    return version\n",
    )
    return marker


def test_a_confirm_tool_s_examples_are_parsed_never_run(project: Project) -> None:
    marker = release_tool(project, ["", "1.2.3 --push"])
    assert nock(project.root, "check", "nock-tools").returncode == 0
    assert not marker.exists()
    assert project.store.rows("SELECT tool FROM calls WHERE tool = 'release'") == []
    assert nock(project.root, "release", "--help").stdout.count(".nock/nock release 1.2.3") == 1


def test_a_confirm_tool_s_example_that_calls_it_wrong_fails_the_check(project: Project) -> None:
    marker = release_tool(project, ["--psh", "a b"])
    result = nock(project.root, "check", "nock-tools")
    assert result.returncode == 1
    assert "`release --psh` (.nock/tools/release.py) is called wrong" in result.stdout
    assert "`release a b` (.nock/tools/release.py) is called wrong" in result.stdout
    assert not marker.exists()


def test_a_hook_needs_its_event_wired(project: Project) -> None:
    write_tool(
        project,
        "hooks",
        "import nock\n\n@nock.hook('tool-failed')\ndef remind(payload):\n    return 'x'\n",
    )
    result = nock(project.root, "check", "nock-wiring")
    assert result.returncode == 1 and "`.nock/nock init` wires it" in result.stdout
    assert nock(project.root, "init").returncode == 0
    assert nock(project.root, "check", "nock-wiring").returncode == 0


NARROWED = """
[checks.unit]
command = "echo all >> ran.log"
focus_command = "echo related >> ran.log; echo"
paths = ["web/**"]

[checks.build]
command = "echo build >> ran.log"
paths = ["web/**"]
gate_only = true
"""


def test_a_focus_command_takes_the_changes_and_a_gate_only_check_waits_for_the_gate(
    project: Project,
) -> None:
    with (project.root / ".gitignore").open("a", encoding="utf-8") as ignore:
        ignore.write("ran.log\n")
    git(project.root, "add", ".gitignore")
    configure(project, NARROWED)
    ran = project.root / "ran.log"

    def checked(*arguments: str) -> list[str]:
        ran.unlink(missing_ok=True)
        assert nock(project.root, "check", *arguments).returncode == 0
        return sorted(ran.read_text(encoding="utf-8").split()) if ran.exists() else []

    (project.root / "web").mkdir()
    (project.root / "web" / "page.tsx").write_text("export {}\n", encoding="utf-8")
    assert checked() == ["related"], "a source change runs the focused command, and no build"
    assert checked("--all") == ["all", "build"]
    assert checked("build") == ["build"], "a gate-only check runs when named"
    (project.root / "unrelated.txt").write_text("x\n", encoding="utf-8")
    assert checked() == ["all"], "a change no check names runs every check whole, but the gate-only"
    (project.root / "unrelated.txt").unlink()
    (project.root / "web" / "page.tsx").unlink()
    (project.root / "web" / "old.tsx").write_text("export {}\n", encoding="utf-8")
    git(project.root, "add", "web/old.tsx")
    git(project.root, "commit", "-qm", "old")
    (project.root / "web" / "old.tsx").unlink()
    assert checked() == ["all"], "a deleted path cannot be pointed at, so the whole command runs"


def test_focus_globs_narrow_a_focus_command(project: Project) -> None:
    configure(
        project,
        '[checks.unit]\ncommand = "true"\nfocus_command = "true"\n'
        'paths = ["web/**"]\nfocus = ["web/**/*.test.ts"]\n',
    )
    checks = Checks(project)
    (project.root / "web").mkdir()
    (project.root / "web" / "a.test.ts").write_text("x\n", encoding="utf-8")
    assert checks.affected({"unit"}, ["web/a.test.ts"]) == ({"unit"}, {"unit": ["web/a.test.ts"]})
    assert checks.affected({"unit"}, ["web/a.test.ts", "web/a.ts"]) == ({"unit"}, {})


def test_focused_paths_are_relative_to_the_check_s_directory(project: Project) -> None:
    (project.root / "web").mkdir()
    (project.root / "web" / "keep").write_text("", encoding="utf-8")
    git(project.root, "add", "web/keep")
    configure(
        project,
        '[checks.unit]\ncommand = "exit 1"\nfocus_command = "ls"\ndirectory = "web"\n'
        'paths = ["web/**"]\n',
    )
    (project.root / "web" / "page.tsx").write_text("export {}\n", encoding="utf-8")
    assert nock(project.root, "check").returncode == 0, "`ls page.tsx` in web/ finds it"
