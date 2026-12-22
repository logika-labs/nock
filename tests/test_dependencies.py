"""A check's map of what each test file depends on: recorded by a whole run on
the main branch's code, then choosing the tests a branch's changes reach."""

from __future__ import annotations

import json
import os
import shlex
import stat
import sys
from pathlib import Path

import pytest

from nock.dependencies import Map
from nock.project import Project

from .conftest import git, nock, toml_string

FILES = {
    ".gitignore": "ran.log\nbin/\n",
    "pytest.ini": "[pytest]\ntestpaths = tests\naddopts = -p no:cacheprovider\n",
    "requirements.lock": "pytest==8\n",
    "app/__init__.py": "",
    # Read once, by a cached function: the second test file to ask gets the prices without reading.
    "app/prices.py": "import functools\nimport json\nfrom pathlib import Path\n\n"
    "@functools.lru_cache(maxsize=None)\ndef prices():\n"
    "    return json.loads((Path(__file__).parent.parent / 'data' / 'prices.json').read_text())\n",
    "app/words.py": "from app import helpers\n\ndef shout(word):\n    return word.upper() + '!'\n",
    # Imported on the way, never run: no test depends on what helpers imports in turn.
    "app/helpers.py": "from app import deep\n",
    "app/deep.py": "DEPTH = 1\n",
    "data/prices.json": '{"tea": 3}\n',
    "data/notes/a.txt": "a\n",
    "docs/guide.md": "# A guide no test reads\n",
    "scripts/hello.py": "print('hello')\n",
    "greeter/main.c": "int main(void) { return 0; }\n",
    "tests/conftest.py": "import pytest\nfrom pathlib import Path\n\n"
    "@pytest.fixture(autouse=True)\ndef ran(request):\n"
    "    with open(Path(__file__).parent.parent / 'ran.log', 'a') as log:\n"
    "        log.write(request.node.path.name + '\\n')\n",
    "tests/test_prices.py": "from app.prices import prices\n\n"
    "def test_tea():\n    assert prices()['tea'] == 3\n",
    "tests/test_total.py": "from app.prices import prices\n\n"
    "def test_total():\n    assert sum(prices().values()) == 3\n",
    "tests/test_words.py": "from app.words import shout\n\n"
    "def test_shout():\n    assert shout('hi') == 'HI!'\n",
    "tests/test_listing.py": "import os\n\n"
    "def test_notes():\n    assert 'a.txt' in os.listdir('data/notes')\n",
    "tests/test_program.py": "import subprocess\nimport sys\n\n"
    "def test_runs():\n"
    # cmd.exe, which runs a `.cmd`, reads a slash as a switch.
    "    greet = 'bin\\\\greet.cmd' if sys.platform == 'win32' else 'bin/greet'\n"
    "    assert subprocess.run([greet], check=True, capture_output=True).stdout.split() == [b'hi']\n"
    "    subprocess.run([sys.executable, 'scripts/hello.py'], check=True)\n"
    "    subprocess.run('git --version', shell=True, check=True, capture_output=True)\n",
}


def configure(project: Project, extra: str = "") -> None:
    for name, text in FILES.items():
        path = project.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    # A program the project builds: Windows starts a script only as a `.cmd`.
    (project.root / "bin").mkdir()
    if sys.platform == "win32":
        (project.root / "bin" / "greet.cmd").write_text("@echo hi\n", encoding="utf-8")
    else:
        greet = project.root / "bin" / "greet"
        greet.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
        greet.chmod(greet.stat().st_mode | stat.S_IEXEC)
    config = project.root / ".nock" / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8")
        + f"\n[checks.unit]\ncommand = {toml_string(f'{shlex.quote(sys.executable)} -m pytest -q')}\n"
        'record = "pytest"\npaths = ["**", "!ran.log", "!data/**"]\nfocus = ["tests/**/test_*.py"]\n'
        'lockfiles = ["requirements.lock"]\n'
        '[checks.unit.sources]\n"bin/*" = ["greeter/**"]\n"program:git" = ["tools/**"]\n' + extra,
        encoding="utf-8",
    )
    git(project.root, "add", "-A")
    git(project.root, "commit", "-qm", "A project with tests")


def ran(project: Project, *arguments: str) -> tuple[int, list[str]]:
    """`nock check`'s exit code and the test files it ran."""
    log = project.root / "ran.log"
    log.unlink(missing_ok=True)
    result = nock(project.root, "check", *arguments)
    print(result.stdout, result.stderr)  # what a failing test shows of why
    code = result.returncode
    return code, sorted(set(log.read_text(encoding="utf-8").split())) if log.exists() else []


EVERY = ["test_listing.py", "test_prices.py", "test_program.py", "test_total.py", "test_words.py"]


def test_a_whole_run_on_main_records_what_each_test_file_depends_on(project: Project) -> None:
    configure(project)
    assert ran(project, "--all") == (0, EVERY)
    found = Map.read(project.root / ".nock" / "local" / "dependencies" / "unit.json")
    assert found is not None and found.commit == git(project.root, "rev-parse", "HEAD")
    tests = found.tests
    assert {"app/prices.py", "data/prices.json", "tests/conftest.py"} <= set(
        tests["tests/test_prices.py"]
    )
    assert "data/prices.json" in tests["tests/test_total.py"], (
        "what a cached function read once is every caller's"
    )
    assert "data/prices.json" not in tests["tests/test_words.py"]
    assert "data/notes/**" in tests["tests/test_listing.py"]
    assert {"greeter/**", "scripts/hello.py", "tools/**"} <= set(tests["tests/test_program.py"]), (
        "a built program stands for its sources, as one on PATH does, and a script on a command"
        " line for itself"
    )
    assert not any("docs/guide.md" in paths for paths in tests.values())


def test_a_branch_runs_the_tests_its_changes_reach(project: Project) -> None:
    configure(project)
    assert ran(project, "--all")[0] == 0
    git(project.root, "checkout", "-qb", "change")
    guide = project.root / "docs" / "guide.md"
    guide.write_text("# A guide no test reads, reworded\n", encoding="utf-8")
    assert ran(project) == (0, []), "a change no test reads runs nothing"
    prices = project.root / "data" / "prices.json"
    prices.write_text('{"tea": 4}\n', encoding="utf-8")
    assert ran(project) == (1, ["test_prices.py", "test_total.py"]), (
        "a data file's change runs the tests that read it, though the check's paths leave it out,"
        " and they fail on it"
    )
    git(project.root, "checkout", "-q", "data/prices.json")
    (project.root / "data" / "notes" / "b.txt").write_text("b\n", encoding="utf-8")
    assert ran(project) == (0, ["test_listing.py"]), "a listed directory's new file"
    (project.root / "data" / "notes" / "b.txt").unlink()
    (project.root / "greeter" / "main.c").write_text("int main(void) { return 1; }\n")
    assert ran(project) == (0, ["test_program.py"]), "a built program's source"
    git(project.root, "checkout", "-q", "greeter/main.c")
    (project.root / "app" / "words.py").write_text(
        "from app import helpers\n\ndef shout(word):\n    return word.upper() + '!' \n",
        encoding="utf-8",
    )
    (project.root / "tests" / "test_new.py").write_text("def test_new():\n    pass\n")
    assert ran(project) == (0, ["test_new.py", "test_words.py"]), (
        "the code a test imports, and a test the map does not know"
    )
    (project.root / "app" / "deep.py").write_text("DEPTH = 2\n", encoding="utf-8")
    assert ran(project) == (0, ["test_new.py", "test_words.py"]), (
        "a module only reached through imports of code that never ran is no test's"
    )
    (project.root / "app" / "helpers.py").write_text("from app import deep\n\n", encoding="utf-8")
    assert ran(project) == (0, ["test_new.py", "test_words.py"])
    (project.root / "requirements.lock").write_text("pytest==9\n", encoding="utf-8")
    assert ran(project) == (0, sorted([*EVERY, "test_new.py"])), (
        "another lockfile than the map's runs everything"
    )


def test_without_a_trusted_map_the_check_runs_whole(project: Project) -> None:
    configure(project, "")
    git(project.root, "checkout", "-qb", "change")
    (project.root / "docs" / "guide.md").write_text("# Reworded\n", encoding="utf-8")
    assert ran(project) == (0, EVERY), "no map: everything, and a branch run records none"
    assert not (project.root / ".nock" / "local" / "dependencies" / "unit.json").exists()
    git(project.root, "checkout", "-q", "main")
    git(project.root, "checkout", "-q", "docs/guide.md")
    assert ran(project, "unit")[0] == 0, "a named check is a whole run, on main it records"
    git(project.root, "checkout", "-q", "change")
    (project.root / "docs" / "guide.md").write_text("# Reworded\n", encoding="utf-8")
    assert ran(project) == (0, [])
    config = project.root / ".nock" / "local" / "config.toml"
    config.write_text(config.read_text(encoding="utf-8") + "[checks]\nmap_age = 0\n")
    assert ran(project) == (0, EVERY), "a map older than checks.map_age is not trusted"


def test_a_split_suite_records_in_parts(project: Project) -> None:
    configure(project)
    assert ran(project, "unit", "--", "tests/test_words.py") == (0, ["test_words.py"])
    assert ran(project, "unit", "--", "tests/test_prices.py") == (0, ["test_prices.py"])
    found = Map.read(project.root / ".nock" / "local" / "dependencies" / "unit.json")
    assert found is not None
    assert sorted(found.tests) == ["tests/test_prices.py", "tests/test_words.py"]
    git(project.root, "checkout", "-qb", "change")
    (project.root / "app" / "words.py").write_text("def shout(word):\n    return 'HI!'\n")
    assert ran(project) == (
        0,
        ["test_listing.py", "test_program.py", "test_total.py", "test_words.py"],
    ), "the tests no part recorded run too"
    assert nock(project.root, "check", "--all", "--", "x").returncode == 40


FAKE_GH = """import json, shutil, sys
from pathlib import Path

served = Path({served!r})
if sys.argv[1:3] == ["run", "list"]:
    print(json.dumps([{{"databaseId": 7, "headSha": {commit!r}, "status": "completed"}}]))
elif sys.argv[1:3] == ["run", "download"]:
    target = Path(sys.argv[sys.argv.index("--dir") + 1]) / "nock-dependencies (python)"
    shutil.copytree(served, target)
    Path({calls!r}).open("a").write("download\\n")
"""


def test_a_branch_fetches_the_map_ci_recorded(
    project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(project, "")
    assert ran(project, "--all")[0] == 0
    local = project.root / ".nock" / "local" / "dependencies"
    served = tmp_path / "served"
    served.mkdir()
    (local / "unit.json").rename(served / "unit.json")
    calls = tmp_path / "calls.log"
    bin_directory = tmp_path / "bin"
    bin_directory.mkdir()
    fake = FAKE_GH.format(
        served=str(served), commit=git(project.root, "rev-parse", "HEAD"), calls=str(calls)
    )
    if sys.platform == "win32":
        (bin_directory / "gh.py").write_text(fake)
        (bin_directory / "gh.cmd").write_text(f'@"{sys.executable}" "%~dp0gh.py" %*\n')
    else:
        gh = bin_directory / "gh"
        gh.write_text(f"#!{sys.executable}\n{fake}")
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    config = project.root / ".nock" / "local" / "config.toml"
    config.write_text(config.read_text(encoding="utf-8") + '[checks]\nmap_workflow = "gate"\n')
    monkeypatch.setenv("PATH", f"{bin_directory}{os.pathsep}{os.environ['PATH']}")
    git(project.root, "checkout", "-qb", "change")
    (project.root / "data" / "notes" / "b.txt").write_text("b\n", encoding="utf-8")
    assert ran(project) == (0, ["test_listing.py"])
    assert ran(project) == (0, ["test_listing.py"])
    assert calls.read_text().split() == ["download"], "once, then not again so soon"
    assert json.loads((local / "fetched").read_text())["run"] == 7


def test_a_branch_older_than_the_map_still_chooses_from_it(project: Project) -> None:
    configure(project)
    git(project.root, "branch", "older")
    (project.root / "tests" / "test_words.py").write_text(
        "from app.words import shout\n\ndef test_shout():\n    assert shout('a') == 'A!'\n"
    )
    git(project.root, "commit", "-qam", "Another word")
    assert ran(project, "--all")[0] == 0
    git(project.root, "checkout", "-q", "older")
    (project.root / "data" / "notes" / "b.txt").write_text("b\n", encoding="utf-8")
    assert ran(project) == (0, ["test_listing.py", "test_words.py"]), (
        "a map main recorded after the branch left serves it, with the test files that differ"
    )
