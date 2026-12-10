"""Sessions read into telemetry, the hooks around them, and nock's rounds:
what a round's parts read, a round that is submitted — or is not — and
sharing its summary."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from nock.hooks import HookRunner
from nock.project import Project
from nock.reflect import Reflection, shape
from nock.rounds import Subround, named
from nock.sessions import Sessions, encoded
from nock.share import Sharing

from .conftest import git, nock, write_tool


def transcript(
    project: Project,
    session: str,
    prompts: list[str],
    commands: list[tuple[str, int, bool]],
    *,
    entrypoint: str = "cli",
    model: str = "claude-test",
) -> Path:
    """A Claude Code transcript: the human's prompts, then Bash calls — each a
    command, how many bytes it printed and whether it failed — a second apart,
    from a session someone works in (`cli`) or a `claude -p` run (`sdk-cli`)."""
    directory = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects" / encoded(project.root)
    directory.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, object]] = []
    second = 0
    # An hour ago, so a round's window in days holds it whatever today is.
    start = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=1)

    def moment() -> str:
        return (start + timedelta(seconds=second)).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    for prompt in prompts:
        records.append(
            {
                "type": "user",
                "timestamp": moment(),
                "cwd": str(project.root),
                "entrypoint": entrypoint,
                "message": {"role": "user", "content": prompt},
            }
        )
    for index, (command, size, failed) in enumerate(commands):
        second += 1
        records.append(
            {
                "type": "assistant",
                "timestamp": moment(),
                "message": {
                    "id": f"m{index}",
                    "model": model,
                    "usage": {
                        "input_tokens": 100,
                        "output_tokens": 20,
                        "cache_read_input_tokens": 1000,
                    },
                    "content": [
                        {
                            "type": "tool_use",
                            "id": f"t{index}",
                            "name": "Bash",
                            "input": {"command": command},
                        }
                    ],
                },
            }
        )
        second += 1
        records.append(
            {
                "type": "user",
                "timestamp": moment(),
                "message": {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": f"t{index}",
                            "content": "x" * size,
                            "is_error": failed,
                        }
                    ],
                },
            }
        )
    path = directory / f"{session}.jsonl"
    path.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")
    return path


def test_a_transcript_becomes_prompts_events_and_cost(project: Project) -> None:
    path = transcript(
        project,
        "s1",
        ["Fix the login bug", "no, the other login"],
        [("pytest -q tests/test_login.py | tail -20", 5000, True), (".nock/nock check", 0, False)],
    )
    Sessions(project).ingest(path)
    session = project.store.rows("SELECT * FROM sessions")[0]
    assert session["title"] == "Fix the login bug" and session["prompts"] == 2
    assert session["input_tokens"] == 200 and session["cache_read_tokens"] == 2000
    events = project.store.rows("SELECT tool, input, failed, output_bytes, duration FROM events")
    assert events[0] == {
        "tool": "Bash",
        "input": "pytest -q tests/test_login.py | tail -20",
        "failed": 1,
        "output_bytes": 5000,
        "duration": 1.0,
    }
    prompts = [row["text"] for row in project.store.rows("SELECT text FROM prompts")]
    assert prompts == ["Fix the login bug", "no, the other login"]
    Sessions(project).ingest(path)
    assert len(project.store.rows("SELECT * FROM events")) == 2


def test_a_session_start_says_only_the_rounds_due_and_its_end_reads_the_transcript(
    project: Project,
) -> None:
    write_tool(
        project,
        "work",
        "import nock\n\n@nock.command\ndef deploy(*, target: str = 'staging'):\n    '''Ship it. Carefully.'''\n",
    )
    start = HookRunner(project, {"session_id": "s2"}).handle("SessionStart")
    line = "nock: due — toolbox.fit; offer the human `/nock-toolbox-fit`, never start one unasked."
    assert start == {
        "systemMessage": line,
        "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": line},
    }
    assert HookRunner(project, {"session_id": "s3"}).handle("SessionStart") is None
    path = transcript(project, "s2", ["Deploy it"], [("make deploy", 10, False)])
    assert (
        HookRunner(project, {"session_id": "s2", "transcript_path": str(path)}).handle("SessionEnd")
        is None
    )
    assert project.store.rows("SELECT id FROM sessions") == [{"id": "s2"}]


def fit(project: Project) -> Subround:
    (subround,) = named(project, "toolbox.fit")
    return subround


def subround(project: Project, name: str) -> Subround:
    (found,) = named(project, name)
    return found


def fit_ran(project: Project, finished: str = "2020-01-01T00:00:00Z") -> None:
    """A fit round on record, as if it had run when FINISHED says, at HEAD."""
    folder = project.root / ".nock" / "shared" / "rounds" / "toolbox.fit" / "2020-01-01"
    folder.mkdir(parents=True, exist_ok=True)
    record = {
        "subround": "toolbox.fit",
        "summary": "set up",
        "changes": [],
        "run": "2020-01-01",
        "finished": finished,
        "commit": git(project.root, "rev-parse", "HEAD"),
    }
    (folder / "record.json").write_text(json.dumps(record), encoding="utf-8")


def configure_round(project: Project, name: str, text: str) -> None:
    path = project.root / ".nock" / "config.toml"
    path.write_text(
        path.read_text(encoding="utf-8") + f'\n[rounds."{name}"]\n{text}\n', encoding="utf-8"
    )


def test_fit_is_due_first_and_the_others_by_their_measure_once_it_ran(project: Project) -> None:
    assert fit(project).due() == "it has never run here"
    assert subround(project, "toolbox.improve").due() == ""
    start = HookRunner(project, {"session_id": "s9"}).handle("SessionStart")
    assert start is not None and start["systemMessage"].startswith("nock: due — toolbox.fit;")
    fit_ran(project)
    configure_round(project, "toolbox.fit", "threshold = 4")
    for index in range(3):
        transcript(project, f"s{index}", ["work"], [])
    Sessions(project).catch_up()
    assert fit(Project.discover(project.root)).due() == ""
    transcript(project, "s3", ["more work"], [])
    Sessions(project).catch_up()
    assert fit(Project.discover(project.root)).due() == "4 of 4 sessions in what Fit looks at"


def test_lines_changed_in_a_rounds_paths_make_it_due_and_its_config_quiets_it(
    project: Project,
) -> None:
    fit_ran(project)
    configure_round(project, "audit.tests", 'paths = ["src/**"]\nthreshold = 10')
    tests = subround(Project.discover(project.root), "audit.tests")
    assert tests.measure()["value"] == 0 and tests.due() == ""
    (project.root / "src").mkdir()
    (project.root / "src" / "app.py").write_text("x = 1\n" * 12, encoding="utf-8")
    (project.root / "docs.md").write_text("words\n" * 50, encoding="utf-8")
    (project.root / "uv.lock").write_text("lock\n" * 50, encoding="utf-8")
    git(project.root, "add", "-A")
    git(project.root, "commit", "-qm", "work")
    tests = subround(Project.discover(project.root), "audit.tests")
    assert tests.measure()["value"] == 12
    assert tests.due() == "12 of 10 lines changed in what Tests looks at"
    security = subround(Project.discover(project.root), "audit.security")
    assert security.due() == "uv.lock since the last run"
    # Snoozed in the config until a later day, or until twice the changes; then off.
    configure_round(project, "audit.security", 'snooze_until = "2999-01-01"')
    assert subround(Project.discover(project.root), "audit.security").due() == ""
    config = project.root / ".nock" / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            "threshold = 10", "threshold = 10\nsnooze_at = 24"
        ),
        encoding="utf-8",
    )
    assert subround(Project.discover(project.root), "audit.tests").due() == ""
    config.write_text(
        config.read_text(encoding="utf-8").replace("snooze_at = 24", "enabled = false"),
        encoding="utf-8",
    )
    again = subround(Project.discover(project.root), "audit.tests")
    assert not again.adopted() and again.due() == ""


def test_the_material_starts_from_the_work_and_names_the_waste(project: Project) -> None:
    write_tool(
        project, "work", "import nock\n\n@nock.command\ndef unused():\n    '''Never called.'''\n"
    )
    git(project.root, "commit", "--allow-empty", "-qm", "Add login rate limiting")
    for index in range(3):
        transcript(
            project,
            f"session-{index}",
            ["Why does login fail?", "no — run the slow suite too"],
            [
                ("cd app && pytest -q tests/ | tail -30", 9000, True),
                ("grep -rn TODO src", 300, False),
                ("pytest -q tests/", 9000, True),
            ],
        )
    nock(project.root, "unusd")
    for _ in range(12):
        nock(project.root, "query", "calls", "--limit", "1")
    started = subround(project, "toolbox.improve").start()
    material = (project.root / started["material"]["process"]).read_text(encoding="utf-8")
    assert material.index("# What the human asked for") < material.index("# The toolbox")
    assert "- no — run the slow suite too" in material
    assert "Add login rate limiting" in material
    assert "pytest,6,3,6,3," in material
    assert "pytest → grep ×3" in material
    assert "candidates to retire or merge: unused" in material
    assert "`unusd` ×1" in material
    assert "This is the first run." in material


def test_shapes_name_what_a_command_is() -> None:
    assert shape("cd src && FOO=1 python -m pytest -x tests") == "python -m pytest"
    assert shape("git log --oneline | head") == "git log"
    assert shape("ls -la") == "ls"


def submit(project: Project, record: dict[str, object]) -> subprocess.CompletedProcess[str]:
    return nock(project.root, "reflect", "--submit", json.dumps(record))


RECORD = {
    "subround": "toolbox.fit",
    "summary": "Added nothing; calls is fine.",
    "changes": [
        {"kind": "other", "target": "calls", "why": "used twice", "expect": "calls stays under 1k"}
    ],
}


def test_a_command_that_ran_and_failed_is_not_nock_refusing(project: Project) -> None:
    python = sys.executable
    assert nock(project.root, "run", "--", python, "-c", "exit(1)").returncode == 1
    # pytest's own usage error, or any code a wrapped command exits with, is its answer.
    assert nock(project.root, "run", "--", python, "-c", "exit(42)").returncode == 42
    assert nock(project.root, "query", "calls", "--bogus").returncode == 40
    assert submit(project, RECORD).returncode == 42
    reflection = Reflection(project)
    metrics = reflection.metrics(reflection.window())
    assert (metrics["nock_failed"], metrics["nock_refused"], metrics["nock_broke"]) == (2, 2, 0)
    stats = {
        row["tool"]: row
        for row in json.loads(nock(project.root, "query", "stats", "--json").stdout)
    }
    assert (stats["run"]["failed"], stats["run"]["refused"]) == (2, 0)
    assert (stats["query"]["failed"], stats["query"]["refused"]) == (0, 1)


def test_a_round_is_submitted_with_its_report_its_summary_and_its_numbers(
    project: Project,
) -> None:
    for _ in range(2):
        nock(project.root, "query", "calls", "--limit", "1")
    assert submit(project, RECORD).returncode == 42
    plan = json.loads(nock(project.root, "reflect", "toolbox", "--json").stdout)
    assert [entry["subround"] for entry in plan["subrounds"]] == ["toolbox.fit", "toolbox.improve"]
    rounds = {
        name: json.loads(nock(project.root, "reflect", name, "--json").stdout)
        for name in ("toolbox.improve", "toolbox.fit")
    }
    material = {
        part: Path(path).read_text(encoding="utf-8")
        for begun in rounds.values()
        for part, path in begun["material"].items()
    }
    assert "This is the first run." in material["process"]
    assert "# The memory as it stands" in material["knowledge"]
    assert "Read first" in material["knowledge"]
    assert "these numbers are the baseline" in material["evidence"]
    assert "`toolbox.improve` (on; " in material["catalogue"]
    assert "`logika.instrument` (cannot run here: not a Logika project" in material["catalogue"]
    begun = rounds["toolbox.fit"]
    assert begun["brief"] == ".nock/nock docs toolbox.fit"
    assert nock(project.root, "docs", "toolbox.fit").stdout.startswith("# The toolbox.fit subround")
    (agent,) = begun["agents"]
    assert agent["type"] == "nock-toolbox-fit" and Path(agent["brief"]).parts[-2:] == (
        "agents",
        "fit.md",
    )
    assert agent["reads"] == [
        begun["material"][part] for part in ("evidence", "catalogue", "knowledge")
    ]
    report, share = (Path(path) for path in begun["write"])
    refused = submit(project, RECORD)
    assert refused.returncode == 42 and "write report.md and share.md" in refused.stderr
    wrong = submit(project, {**RECORD, "changes": [{**RECORD["changes"][0], "kind": "add"}]})  # type: ignore[dict-item]
    assert wrong.returncode == 40 and "not add" in wrong.stderr

    report.write_text("# The run\n\nNothing needs you.\n", encoding="utf-8")
    share.write_text(
        "A small project. See README.md, or write to test@example.com.\n", encoding="utf-8"
    )
    named_ = submit(project, RECORD)
    assert named_.returncode == 1 and "names `README.md`" not in named_.stdout
    assert "names `test@example.com`" in named_.stdout
    share.write_text(
        "A small project, a few days in; the toolbox is barely used yet.\n", encoding="utf-8"
    )
    finished = submit(project, RECORD)
    assert finished.returncode == 0, finished.stdout + finished.stderr
    assert git(project.root, "status", "--porcelain") == ""
    assert any(
        subject.startswith(f"toolbox.fit run {begun['run']}")
        for subject in git(project.root, "log", "-4", "--format=%s").splitlines()
    )
    assert "report the subround to the session that ran it" in finished.stdout
    (round_,) = fit(project).runs.all()
    assert round_["subround"] == "toolbox.fit" and round_["since"] is None
    assert round_["changes"][0]["expect"] == "calls stays under 1k"
    assert round_["metrics"]["nock_calls"] >= 2 and round_["shared"] is None
    record = project.root / ".nock" / "shared" / "rounds" / "toolbox.fit" / begun["run"]
    assert {path.name for path in record.iterdir()} == {"record.json"}
    assert report.parent == project.local / "reflections" / "toolbox.fit" / begun["run"]

    toolbox = rounds["toolbox.improve"]
    (project.root / toolbox["write"][0]).write_text(
        "# The toolbox\n\nNothing changed.\n", encoding="utf-8"
    )
    done = submit(project, {**RECORD, "subround": "toolbox.improve"})
    assert done.returncode == 0, done.stdout + done.stderr
    (kept,) = subround(project, "toolbox.improve").runs.all()
    assert kept["snapshot"]["query"]["calls"] == 2

    again = fit(project).start()
    assert again["run"] == f"{begun['run']}-2"
    evidence = Path(again["material"]["evidence"]).read_text(encoding="utf-8")
    assert f"| {begun['run']} | this window |" in evidence
    process = Path(subround(project, "toolbox.improve").start()["material"]["process"]).read_text(
        encoding="utf-8"
    )
    assert "# The last run" in process and "expected calls stays under 1k" in process


def test_a_second_start_picks_up_the_open_round_and_rewrites_nothing(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    first = json.loads(nock(project.root, "reflect", "toolbox.fit", "--json").stdout)
    evidence = Path(first["material"]["evidence"])
    evidence.write_text("the material as the first start wrote it\n", encoding="utf-8")
    kept = project.local / "reflections" / "toolbox.fit" / first["run"] / "run.json"
    begun = json.loads(kept.read_text(encoding="utf-8"))
    for _ in range(3):
        nock(project.root, "query", "calls", "--limit", "1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s2")
    second = json.loads(nock(project.root, "reflect", "toolbox.fit", "--json").stdout)
    assert second["run"] == first["run"] and second["material"] == first["material"]
    assert f"the run {first['run']}, started {begun['started']}" in second["picked_up"]
    assert evidence.read_text(encoding="utf-8") == "the material as the first start wrote it\n"
    again = json.loads(kept.read_text(encoding="utf-8"))
    assert again["metrics"] == begun["metrics"] and again["sessions"] == ["s1", "s2"]


def test_a_summary_is_vetted_and_shared_only_when_sent(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    received: list[dict[str, object]] = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            body = json.dumps({"id": 1}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *arguments: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    local = project.root / ".nock" / "local" / "config.toml"
    local.write_text(
        local.read_text(encoding="utf-8")
        + f'[endpoints]\nreflections = "http://127.0.0.1:{server.server_address[1]}/"\n',
        encoding="utf-8",
    )
    started = fit(project).start()
    for path, text in zip(
        started["write"], ("# Report\n", "Early days; little to say.\n"), strict=True
    ):
        (project.root / path).write_text(text, encoding="utf-8")
    assert submit(project, RECORD).returncode == 0
    assert Sharing(project).unshared() == started["run"]
    assert json.loads(nock(project.root, "status", "--json").stdout)["unshared"] == started["run"]
    begun = HookRunner(project, {"session_id": "s1"}).handle("SessionStart")
    assert begun is None or "shared" not in json.dumps(begun)

    def vetted() -> int:
        return len(project.store.rows("SELECT id FROM sessions WHERE role = 'sharer'"))

    shown = json.loads(nock(project.root, "share", "--json").stdout)
    assert shown["text"] == "Early days, vetted." and received == [] and vetted() == 1
    nock(project.root, "share")
    assert vetted() == 1
    monkeypatch.setenv("FAKE_SHARE", "Early days, says test@example.com.")
    named = nock(project.root, "share", '{"again": true}')
    assert named.returncode == 1 and "names `test@example.com`" in named.stdout
    monkeypatch.delenv("FAKE_SHARE")
    sent = nock(project.root, "share", '{"send": true}', "--json")
    assert sent.returncode == 0, sent.stderr
    assert json.loads(sent.stdout)["id"] == 1 and vetted() == 2
    assert received == [{"summary": "Early days, vetted.", "round": started["run"]}]
    assert Sharing(project).unshared() is None
    assert git(project.root, "status", "--porcelain") == ""

    # Once the owner said yes, submitting the fit round vets and sends it.
    assert nock(project.root, "config", "share", "true").returncode == 0
    again = fit(project).start()
    for path in again["write"]:
        (project.root / path).write_text(
            "A week on; the toolbox is used daily.\n", encoding="utf-8"
        )
    submitted = submit(project, RECORD)
    assert submitted.returncode == 0, submitted.stderr
    assert received[-1] == {"summary": "Early days, vetted.", "round": again["run"]}
    assert Sharing(project).unshared() is None and vetted() == 3
    assert git(project.root, "status", "--porcelain") == ""
    server.shutdown()
    server.server_close()


def test_init_installs_the_skills(project: Project) -> None:
    skills = project.root / ".claude" / "skills"
    for name, target in (
        ("nock-toolbox", "toolbox"),
        ("nock-toolbox-fit", "toolbox.fit"),
        ("nock-toolbox-improve", "toolbox.improve"),
        ("nock-audit", "audit"),
        ("nock-audit-security", "audit.security"),
        ("nock-fuzz-api", "fuzz.api"),
    ):
        lead = (skills / name / "SKILL.md").read_text(encoding="utf-8")
        assert lead.startswith(f"---\nname: {name}\n")
        assert lead.endswith(f"\n---\n\nRun `.nock/nock docs {target}` and do what it says.\n")
        assert {path.name for path in (skills / name).iterdir()} == {"SKILL.md"}
    assert all(path.name.startswith("nock-") for path in skills.iterdir())
    assert "each of its subrounds in its own agent: fit, improve." in (
        skills / "nock-toolbox" / "SKILL.md"
    ).read_text(encoding="utf-8")
    assert not (skills / "logika-instrument").exists(), "no logika.json here (tests/test_logika.py)"
    agents = project.root / ".claude" / "agents"
    assert {path.name for path in agents.iterdir()} == {
        "nock-toolbox-improve.md", "nock-toolbox-fit.md",
        "nock-audit-security.md", "nock-audit-tests-package.md", "nock-audit-tests-promises.md",
    }  # fmt: skip
    toolbox = (agents / "nock-toolbox-improve.md").read_text(encoding="utf-8")
    assert toolbox.startswith("---\nname: nock-toolbox-improve\n")
    assert toolbox.endswith("Run `.nock/nock docs reflection.improve` and do what it says.\n")
    assert ".nock/nock docs --full tools tools.signature" in (
        nock(project.root, "docs", "reflection.improve").stdout
    )
    assert not (skills / "nock-triage").exists()
    work = (skills / "nock-work" / "SKILL.md").read_text(encoding="utf-8")
    assert work.endswith("\n---\n\nRun `.nock/nock docs work` and do what it says.\n")
    assert not (project.root / ".agents").exists(), "no Codex here (tests/test_harnesses.py)"
    printed = nock(project.root, "docs", "work").stdout
    assert ".nock/nock docs work.subagent" in printed and "never `--all`" in printed
    assert (
        "Never kill a process you didn't start"
        in nock(project.root, "docs", "work.subagent").stdout
    )
    assert nock(project.root, "init").returncode == 0


def test_init_removes_the_skills_and_subagents_no_round_has_any_more(
    project: Project,
) -> None:
    pointer = "---\nname: {}\ndescription: Earlier.\n---\n\nRun `.nock/nock docs {}` and do what it says.\n"
    old = {
        ".claude/skills/earlier/SKILL.md": pointer.format("earlier", "earlier"),
        ".claude/agents/earlier-part.md": pointer.format("earlier-part", "reflection.earlier"),
    }
    own = {
        ".claude/skills/ours/SKILL.md": "---\nname: ours\ndescription: Ours.\n---\n\nDo ours.\n",
        ".claude/agents/ours.md": "---\nname: ours\n---\n\nRun `.nock/nock docs work`, then ours.\n",
    }
    for relative, text in (old | own).items():
        (project.root / relative).parent.mkdir(parents=True, exist_ok=True)
        (project.root / relative).write_text(text, encoding="utf-8")
    # A round turned off takes its skills and subagents with it.
    configure_round(project, "audit.tests", "enabled = false")
    assert nock(project.root, "init").returncode == 0
    assert not any((project.root / relative).exists() for relative in old)
    assert not (project.root / ".claude" / "skills" / "earlier").exists()
    assert not (project.root / ".claude" / "skills" / "nock-audit-tests").exists()
    assert not (project.root / ".claude" / "agents" / "nock-audit-tests-package.md").exists()
    assert all(
        (project.root / relative).read_text(encoding="utf-8") == text
        for relative, text in own.items()
    )
    assert (project.root / ".claude" / "skills" / "nock-work" / "SKILL.md").is_file()
    assert (project.root / ".claude" / "skills" / "nock-audit-security" / "SKILL.md").is_file()
    assert (project.root / ".claude" / "agents" / "nock-toolbox-improve.md").is_file()


def test_a_round_s_window_opens_at_its_moment_whatever_the_machine_s_time_zone(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = fit(project).start()
    for path in started["write"]:
        (project.root / path).write_text("Early days; little to say.\n", encoding="utf-8")
    assert submit(project, RECORD).returncode == 0
    (finished,) = (record["finished"] for record in fit(project).runs.all())
    # Nine hours east of UTC: the window's `Z` moment must not be read as local
    # time, which would count this commit from an hour before the round.
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    before = datetime.fromisoformat(finished.replace("Z", "+00:00")) - timedelta(hours=1)
    monkeypatch.setenv("GIT_COMMITTER_DATE", before.isoformat())
    git(project.root, "commit", "--allow-empty", "-qm", "Before the round")
    reflection = Reflection(project)
    assert reflection.metrics(reflection.window())["commits"] == 0


def test_a_session_cannot_end_its_turn_with_the_round_it_started_open(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    def stop(session: str, active: bool = False) -> dict[str, object] | None:
        payload = {"session_id": session, "stop_hook_active": active}
        return HookRunner(project, payload).handle("Stop")

    assert stop("s1") is None
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    rounds = {
        name: json.loads(nock(project.root, "reflect", name, "--json").stdout)
        for name in ("toolbox.fit", "toolbox.improve")
    }
    assert rounds["toolbox.fit"]["submit"].startswith(
        '.nock/nock reflect --submit \'{"subround": "toolbox.fit"'
    )
    refused = stop("s1")
    assert refused is not None and refused["decision"] == "block"
    reason = str(refused["reason"])
    for name, begun in rounds.items():
        assert f"the {name} run {begun['run']} is under way and not finished" in reason
    assert "write report.md" in reason and "write share.md" in reason
    assert '`.nock/nock reflect --submit \'{"subround": "toolbox.fit", …}\'` records it' in reason
    assert stop("s1", active=True) is None
    assert stop("s2") is None
    for begun in rounds.values():
        for path in begun["write"]:
            (project.root / path).write_text("Early days.\n", encoding="utf-8")
    (project.root / ".nock" / "shared" / "memory.md").write_text(
        "- a line\n" * 1000, encoding="utf-8"
    )
    reason = str((stop("s1") or {})["reason"])
    assert "report.md" not in reason and "the memory is 9,000 characters" in reason
    (project.root / ".nock" / "shared" / "memory.md").write_text("# Memory\n", encoding="utf-8")
    for name in rounds:
        done = submit(project, {**RECORD, "subround": name})
        assert done.returncode == 0, done.stdout + done.stderr
    assert stop("s1") is None


def test_the_stop_waits_with_a_round_s_lead_while_its_parts_run_in_the_background(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    assert nock(project.root, "reflect", "toolbox.fit").returncode == 0
    path = project.root / "s1.jsonl"

    def launched(agent: str) -> dict[str, object]:
        text = f"Async agent launched successfully.\nagentId: {agent} (internal ID)\n"
        result = {
            "type": "tool_result",
            "tool_use_id": agent,
            "content": [{"type": "text", "text": text}],
        }
        return {"type": "user", "message": {"role": "user", "content": [result]}}

    def notified(agent: str) -> dict[str, object]:
        text = f"<task-notification>\n<task-id>{agent}</task-id>\n<status>completed</status>\n"
        return {"type": "user", "message": {"role": "user", "content": text}}

    def stop(*records: dict[str, object]) -> dict[str, object] | None:
        path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
        payload = {"session_id": "s1", "transcript_path": str(path), "stop_hook_active": False}
        return HookRunner(project, payload).handle("Stop")

    parts = [launched(agent) for agent in ("toolbox", "map", "nock")]
    assert stop(*parts) is None
    assert stop(*parts, notified("map"), notified("nock")) is None
    refused = stop(*parts, notified("map"), notified("nock"), notified("toolbox"))
    assert refused is not None and refused["decision"] == "block"
    assert "is under way and not finished" in str(refused["reason"])


def test_reflect_lists_the_subrounds_plans_a_round_and_starts_a_subround(
    project: Project,
) -> None:
    unknown = nock(project.root, "reflect", "lgika")
    assert unknown.returncode == 44 and "did you mean `reflect logika`" in unknown.stderr
    elsewhere = nock(project.root, "reflect", "logika")
    assert elsewhere.returncode == 42 and "not a Logika project" in elsewhere.stderr
    assert nock(project.root, "reflect", "--task", "logika").returncode == 40
    listed = {
        row["subround"]: row for row in json.loads(nock(project.root, "reflect", "--json").stdout)
    }
    assert set(listed) == {
        "toolbox.improve", "toolbox.fit", "logika.analytics",
        "logika.instrument", "audit.performance", "audit.security", "audit.tests", "fuzz.api",
        "fuzz.ui",
    }  # fmt: skip
    assert not listed["logika.instrument"]["on"]
    assert "not a Logika project" in listed["logika.instrument"]["unavailable"]
    assert listed["logika.instrument"]["skill"] == "/logika-instrument"
    assert listed["audit.performance"]["on"] and listed["audit.tests"]["unavailable"] is None
    assert listed["toolbox.fit"]["on"] and listed["toolbox.fit"]["skill"] == "/nock-toolbox-fit"
    assert listed["toolbox.fit"]["due"] == "it has never run here"
    assert listed["toolbox.improve"]["due"] is None and listed["toolbox.improve"]["last"] is None
    assert listed["audit.tests"]["measure"]["threshold"] == 500
    assert "task" not in listed["fuzz.ui"] and listed["fuzz.ui"]["skill"] == "/nock-fuzz-ui"
    fuzz = json.loads(nock(project.root, "reflect", "fuzz.ui", "--json").stdout)
    assert fuzz["agents"] == [] and fuzz["brief"] == ".nock/nock docs fuzz.ui"
    assert Path(fuzz["material"]["earlier"]).read_text(encoding="utf-8") == "No earlier run.\n"
    assert fuzz["report"].startswith("your final message reports the subround")
    plan = json.loads(nock(project.root, "reflect", "audit", "--json").stdout)
    assert plan["round"] == "audit" and "3 general-purpose subagents" in plan["do"]
    assert [entry["subround"] for entry in plan["subrounds"]] == [
        "audit.performance", "audit.security", "audit.tests",
    ]  # fmt: skip
    assert plan["subrounds"][1]["prompt"] == (
        "Run `.nock/nock docs audit.security` and do what it says: you lead this subround,"
        " and your final message reports it."
    )
    assert not (project.local / "reflections" / "audit.security").exists()
    assert "reflect [NAME] [--submit SUBMIT] —" in nock(project.root).stdout


def test_a_project_s_own_subround_overrides_a_shipped_one_and_adds_its_own(
    project: Project,
) -> None:
    own = project.root / ".nock" / "rounds" / "team" / "docs"
    (own / "agents").mkdir(parents=True)
    (own / "round.toml").write_text(
        'title = "Docs"\nsummary = "Keep the docs true."\nadopted = "always"\n'
        '[material.readme]\ncommand = "cat README.md"\n'
        '[material.recent]\ngit = ["README.md"]\n'
        '[lead]\nreads = ["readme", "recent"]\n'
        '[[agents]]\nname = "docs"\nreads = ["readme"]\n'
        '[end]\ncommit = ["README.md"]\n',
        encoding="utf-8",
    )
    briefs = project.root / ".nock" / "docs" / "briefs"
    briefs.mkdir(parents=True)
    for term, article in (("team", "# The team round"), ("team.docs", "# The docs round")):
        (briefs / f"{term}.md").write_text(
            f"---\nterm: {term}\naliases: []\ndescription: {term}\n---\n\n{article}\n",
            encoding="utf-8",
        )
    (own / "agents" / "docs.md").write_text(
        "---\ndescription: Keeps the docs.\ntools: Read\n---\n\nRead the docs.\n", encoding="utf-8"
    )
    (project.root / "README.md").write_text("# A project\n", encoding="utf-8")
    git(project.root, "add", "README.md")
    git(project.root, "commit", "-qm", "Say what the project is")
    shipped = project.root / ".nock" / "rounds" / "toolbox" / "improve"
    shipped.mkdir(parents=True)
    (shipped / "round.toml").write_text(
        'title = "Our toolbox"\nsummary = "Ours."\n[lead]\nwrites = ["report.md"]\n',
        encoding="utf-8",
    )
    assert subround(project, "toolbox.improve").title == "Our toolbox"
    started = json.loads(nock(project.root, "reflect", "team.docs", "--json").stdout)
    assert started["brief"] == ".nock/nock docs team.docs"
    assert nock(project.root, "docs", "team.docs").stdout.startswith("# The docs round")
    assert Path(started["material"]["readme"]).read_text(encoding="utf-8") == "# A project\n"
    assert "Say what the project is" in Path(started["material"]["recent"]).read_text(
        encoding="utf-8"
    )
    assert started["agents"][0]["type"] == "nock-team-docs"
    assert nock(project.root, "init").returncode == 0
    skills = project.root / ".claude" / "skills"
    assert (
        (skills / "nock-team-docs" / "SKILL.md")
        .read_text(encoding="utf-8")
        .endswith("Run `.nock/nock docs team.docs` and do what it says.\n")
    )
    assert not (skills / "nock-team").exists(), "one subround on: no skill for the round"
    agent = (project.root / ".claude" / "agents" / "nock-team-docs.md").read_text(encoding="utf-8")
    assert agent.startswith("---\nname: nock-team-docs\ndescription: Keeps the docs.\n")
    (project.root / started["write"][0]).write_text("# Docs\n\nTrue.\n", encoding="utf-8")
    (project.root / "README.md").write_text("# A project, documented\n", encoding="utf-8")
    record = {**RECORD, "subround": "team.docs"}
    assert submit(project, record).returncode == 0
    assert git(project.root, "status", "--porcelain", "--", "README.md") == ""
    assert any(
        subject.startswith("team.docs run")
        for subject in git(project.root, "log", "-4", "--format=%s").splitlines()
    )


def test_the_projects_config_turns_a_round_off_and_on(project: Project) -> None:
    own = project.root / ".nock" / "rounds" / "team" / "docs"
    own.mkdir(parents=True)
    (own / "round.toml").write_text(
        'title = "Docs"\nsummary = "Keep the docs true."\n', encoding="utf-8"
    )
    assert subround(project, "team.docs").adopted()
    configure_round(project, "team.docs", "enabled = false")
    assert not subround(Project.discover(project.root), "team.docs").adopted()
