"""The logika round: in a Logika project — a `logika.json` ledger, the `logika`
CLI on PATH (here a stand-in script) — its subrounds, instrument and
analytics, each a run that reads the map or the ledger and the earlier runs'
records, finishes with its report and a ledger that parses, commits the
ledger and its record, and is said to be due, never run unasked."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from nock.hooks import HookRunner
from nock.logika import Analytics, Ledger, Logika
from nock.project import Project
from nock.reflect import Reflection
from nock.rounds import Subround, named

from .conftest import git, nock

# The Python a stand-in `logika` runs.
STAND_IN = "logika_stand_in.py"

LEDGER: dict[str, Any] = {
    "ledger": "shop",
    "params": {"order_id": {"type": "str"}, "amount": {"type": "decimal"}, "sku": {"type": "str"}},
    "events": [
        {
            "name": "checkout",
            "params": ["order_id", "amount"],
            "validate": "amount > 0",
            "span": {"timeout": "2m"},
            "children": [{"name": "reserved", "params": ["sku"]}],
        },
        {"name": "refund", "params": ["order_id", "amount"]},
    ],
    "rules": [{"on": "checkout.order_id", "expect": ["refund.order_id"], "within": "7d"}],
    "invariants": [],
    "components": [
        {
            "name": "shop",
            "paths": ["src/"],
            "languages": ["python"],
            "init": ["src/shop.py"],
            "instrumented": True,
            "conventions": {"helpers": ["traced"]},
        },
        {"name": "worker", "paths": ["worker/"], "languages": ["go"]},
    ],
}
RECORD = {
    "subround": "logika.instrument",
    "summary": "Refunds are positive.",
    "changes": [
        {
            "kind": "validate",
            "target": "refund",
            "why": "no refund of 0 or less in 30 days of data",
            "expect": "fires only on a refund of 0 or less",
            "tested": "quiet in the noise check over the test suite's capture",
        },
        {
            "kind": "instrumentation",
            "target": "refund",
            "why": "the validate reads the amount refunded, which wasn't logged",
            "expect": "amount on every refund",
        },
    ],
}


@pytest.fixture
def on_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A stand-in `logika` on PATH: the round only needs it to be there. What
    it does is the Python in `STAND_IN` beside it, nothing until a test says."""
    directory = tmp_path / "bin"
    directory.mkdir()
    (directory / STAND_IN).write_text("", encoding="utf-8")
    if sys.platform == "win32":
        program = directory / "logika.cmd"
        program.write_text(f'@"{sys.executable}" "%~dp0{STAND_IN}" %*\r\n', encoding="utf-8")
    else:
        program = directory / "logika"
        program.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/{STAND_IN}" "$@"\n',
            encoding="utf-8",
        )
        program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{directory}{os.pathsep}{os.environ['PATH']}")
    return program


@pytest.fixture
def logika(project: Project, on_path: Path) -> Project:
    """A Logika project: its ledger committed, nock re-initialised for it."""
    write_ledger(project, LEDGER)
    (project.root / "src").mkdir()
    (project.root / "src" / "shop.py").write_text("def checkout(): ...\n", encoding="utf-8")
    assert nock(project.root, "init").returncode == 0
    git(project.root, "add", "-A")
    git(project.root, "commit", "-qm", "Instrument the shop")
    return project


def write_ledger(project: Project, ledger: dict[str, Any]) -> None:
    (project.root / "logika.json").write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")


def start(project: Project, name: str) -> dict[str, Any]:
    """`reflect NAME`: a subround's run started, or a round's plan."""
    result = nock(project.root, "reflect", name, "--json")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def submit(project: Project, record: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    return nock(project.root, "reflect", "--submit", json.dumps(record))


def subround(project: Project, name: str) -> Subround:
    (found,) = named(Project.discover(project.root), name)
    return found


def test_a_logika_round_needs_a_ledger_and_the_logika_cli(project: Project, on_path: Path) -> None:
    refused = nock(project.root, "reflect", "logika")
    assert refused.returncode == 42 and "not a Logika project" in refused.stderr
    assert not (project.root / ".claude" / "skills" / "logika").exists()
    assert list(json.loads(nock(project.root, "status", "--json").stdout)["due"]) == ["toolbox.fit"]
    write_ledger(project, LEDGER)
    on_path.unlink()
    refused = nock(project.root, "reflect", "logika")
    assert refused.returncode == 42 and "`logika` is not on PATH" in refused.stderr


def test_init_installs_the_logika_skills_in_a_logika_project(logika: Project) -> None:
    skills = logika.root / ".claude" / "skills"
    assert not (skills / "logika").exists(), "the logika round's parts are its entry points"
    for name, target in (
        ("logika-instrument", "logika.instrument"),
        ("logika-analytics", "logika.analytics"),
    ):
        lead = (skills / name / "SKILL.md").read_text(encoding="utf-8")
        assert lead.startswith(f"---\nname: {name}\n")
        assert lead.endswith(f"Run `.nock/nock docs {target}` and do what it says.\n")
        assert {path.name for path in (skills / name).iterdir()} == {"SKILL.md"}
    assert not (skills / "logika-rules").exists()
    agents = logika.root / ".claude" / "agents"
    instrument = (agents / "logika-instrument.md").read_text(encoding="utf-8")
    assert instrument.startswith("---\nname: logika-instrument\n")
    assert "tools: Read, Grep, Glob, Edit, Write, Bash\n" in instrument
    assert instrument.endswith(
        "Run `.nock/nock docs reflection.logika.instrument` and do what it says.\n"
    )
    analytics = (agents / "logika-analytics.md").read_text(encoding="utf-8")
    assert analytics.endswith(
        "Run `.nock/nock docs reflection.logika.analytics` and do what it says.\n"
    )


def test_init_installs_the_logika_skills_without_the_logika_cli_on_path(
    project: Project, on_path: Path
) -> None:
    write_ledger(project, LEDGER)
    on_path.unlink()
    assert nock(project.root, "init").returncode == 0
    assert (project.root / ".claude" / "skills" / "logika-analytics" / "SKILL.md").is_file()
    assert (project.root / ".claude" / "agents" / "logika-instrument.md").is_file()
    refused = nock(project.root, "reflect", "logika.instrument")
    assert refused.returncode == 42 and "`logika` is not on PATH" in refused.stderr


def test_a_skill_of_the_project_s_own_keeps_its_name_from_a_round(logika: Project) -> None:
    own = logika.root / ".claude" / "skills" / "logika-instrument" / "SKILL.md"
    own.write_text(
        "---\nname: logika-instrument\ndescription: Ours.\n---\n\nLog it.\n", encoding="utf-8"
    )
    assert nock(logika.root, "init").returncode == 0
    assert own.read_text(encoding="utf-8").endswith("Log it.\n")
    analytics = (logika.root / ".claude" / "skills" / "logika-analytics" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    assert analytics.endswith("Run `.nock/nock docs logika.analytics` and do what it says.\n")


def test_the_round_s_plan_is_an_agent_per_subround_and_starts_none(logika: Project) -> None:
    plan = start(logika, "logika")
    assert plan["round"] == "logika" and "dispatch 2 general-purpose subagents" in plan["do"]
    assert [entry["subround"] for entry in plan["subrounds"]] == [
        "logika.analytics",
        "logika.instrument",
    ]
    assert plan["subrounds"][1]["prompt"].startswith(
        "Run `.nock/nock docs logika.instrument` and do what it says"
    )
    assert not (logika.local / "reflections").exists()
    started = start(logika, "logika.analytics")
    assert started["write"] == [
        str(logika.local / "reflections" / "logika.analytics" / started["run"] / "report.md")
    ]
    analytics = Path(started["material"]["analytics"]).read_text(encoding="utf-8")
    assert "3 events, 3 params (0 identities, 0 dimensions), 0 funnels" in analytics
    assert "order_id,str,-,-,-,checkout refund" in analytics
    assert "shop,src/,python,yes,1" in analytics
    assert "worker,worker/,go,no,0" in analytics
    assert "Instrument the shop" in analytics
    assert "This is the first run." in analytics


def test_the_ledger_s_counts_read_the_components_where_logika_json_keeps_them(
    logika: Project,
) -> None:
    """`components` is a top-level section of `logika.json`, beside the ledger's own keys."""
    counts = Ledger(logika).counts(LEDGER)
    assert (counts["components"], counts["instrumented"]) == (2, 1)
    started = start(logika, "logika.analytics")
    analytics = Path(started["material"]["analytics"]).read_text(encoding="utf-8")
    assert "component,paths,languages,instrumented,commits_since" in analytics
    bare = {key: value for key, value in LEDGER.items() if key != "components"}
    assert Analytics(Logika(logika), bare, None).components() == (
        "# Components\n\n`logika.json` names none: the whole repository is one component."
    )


def test_the_analytics_part_reads_what_is_measured(logika: Project) -> None:
    ledger = copy.deepcopy(LEDGER)
    ledger["params"]["user_id"] = {"type": "str", "identity": True, "pii": True}
    ledger["params"]["plan"] = {"type": "str", "dimension": True}
    ledger["events"][0]["params"] += ["user_id", "plan"]
    ledger["events"].append({"name": "signup", "params": ["user_id"]})
    ledger["funnels"] = [
        {"name": "activation", "within": "7d", "steps": ["signup.user_id", "checkout.user_id"]}
    ]
    ledger["milestones"] = [
        {"name": "first_buy", "from": "signup.user_id", "to": "checkout.user_id"}
    ]
    ledger["views"] = [{"name": "Checkout", "panels": [{"event": "checkout", "by": "plan"}]}]
    write_ledger(logika, ledger)
    started = start(logika, "logika.analytics")
    analytics = Path(started["material"]["analytics"]).read_text(encoding="utf-8")
    assert "(1 identities, 1 dimensions), 1 funnels, 1 milestones, 1 views" in analytics
    assert "user_id,str,yes,-,yes,checkout signup" in analytics
    assert "plan,str,-,yes,-,checkout" in analytics
    assert "- funnel `activation` within 7d: signup.user_id → checkout.user_id" in analytics
    assert "- milestone `first_buy`: signup.user_id → checkout.user_id" in analytics
    assert "- view `Checkout`: 1 panels" in analytics


def test_a_logika_run_finishes_and_commits_the_ledger_apart_from_nock_s(
    logika: Project,
) -> None:
    assert submit(logika, RECORD).returncode == 42
    started = start(logika, "logika.instrument")
    refused = submit(logika, RECORD)
    assert refused.returncode == 42 and "write report.md" in refused.stderr
    (logika.root / started["write"][0]).write_text(
        "# The run\n\nRefunds are positive.\n", encoding="utf-8"
    )
    (logika.root / "logika.json").write_text("{ not json", encoding="utf-8")
    broken = submit(logika, RECORD)
    assert broken.returncode == 1 and "logika.json does not parse" in broken.stdout
    ledger = copy.deepcopy(LEDGER)
    ledger["events"][1]["validate"] = "amount > 0"
    write_ledger(logika, ledger)
    unexpected = copy.deepcopy(RECORD)
    del unexpected["changes"][1]["expect"]
    refused = submit(logika, unexpected)
    assert refused.returncode == 40 and "expect" in refused.stderr, refused.stderr
    finished = submit(logika, RECORD)
    assert finished.returncode == 0, finished.stdout + finished.stderr
    assert git(logika.root, "status", "--porcelain") == ""
    # The commit holding the ledger carries the trailer the next run starts from.
    assert git(logika.root, "log", "-1", "--format=%B").splitlines() == [
        f"logika.instrument run {started['run']}: Refunds are positive.",
        "",
        f"Logika-Instrument: {started['run']}",
    ]
    assert "logika.json" in git(logika.root, "log", "-1", "--name-only", "--format=")
    # The report stays on this machine; the lead reports the subround in its final message.
    assert "report the subround to the session that ran it" in finished.stdout
    shared = logika.root / ".nock" / "shared" / "rounds" / "logika.instrument" / started["run"]
    assert sorted(path.name for path in shared.iterdir()) == ["record.json"]
    (record,) = subround(logika, "logika.instrument").runs.all()
    assert record["ledger_before"]["validated"] == 1 and record["ledger"]["validated"] == 2
    assert record["changes"][0]["tested"].startswith("quiet in the noise check")
    assert "tested" not in record["changes"][1]
    assert record["changes"][1]["kind"] == "instrumentation"
    assert subround(logika, "logika.analytics").runs.all() == []
    assert subround(logika, "toolbox.fit").runs.all() == []
    assert Reflection(logika).window().since is None

    again = start(logika, "logika.instrument")
    assert again["run"] == f"{started['run']}-2"
    # A run changing nothing still ends in a commit carrying its trailer.
    (logika.root / again["write"][0]).write_text("# The run\n", encoding="utf-8")
    quiet = {"subround": "logika.instrument", "summary": "Nothing changed.", "changes": []}
    assert submit(logika, quiet).returncode == 0
    assert git(logika.root, "log", "-1", "--format=%(trailers:key=Logika-Instrument)") == (
        f"Logika-Instrument: {again['run']}"
    )


def test_a_logika_round_is_quiet_until_fit_ran_then_due_by_its_measure(logika: Project) -> None:
    def said(session: str) -> str:
        begun = HookRunner(logika, {"session_id": session}).handle("SessionStart")
        return (begun or {}).get("systemMessage", "")

    assert "logika" not in said("s1")
    assert subround(logika, "logika.analytics").due() == ""
    # The fit subround ran: from its run on, each subround is due by its own measure.
    fit = logika.root / ".nock" / "shared" / "rounds" / "toolbox.fit" / "2026-01-01"
    fit.mkdir(parents=True)
    (fit / "record.json").write_text(
        json.dumps(
            {
                "subround": "toolbox.fit",
                "summary": "set up",
                "changes": [],
                "run": "2026-01-01",
                "finished": "2026-01-01T00:00:00Z",
                "commit": git(logika.root, "rev-parse", "HEAD"),
            }
        ),
        encoding="utf-8",
    )
    analytics = subround(logika, "logika.analytics")
    assert analytics.measure()["value"] == 3 and analytics.due() == ""
    ledger = copy.deepcopy(LEDGER)
    ledger["events"] += [{"name": f"extra.{number}"} for number in range(2)]
    write_ledger(logika, ledger)
    due = subround(logika, "logika.analytics").due()
    assert due == "5 of 5 events added to logika.json in what Analytics looks at", due
    standing = json.loads(nock(logika.root, "status", "--json").stdout)["due"]
    assert standing["logika.analytics"] == {"why": due, "skill": "/logika-analytics"}
    assert (
        said("s2")
        == "nock: due — logika.analytics; offer the human `/logika-analytics`, never start one unasked."
    )
    assert said("s3") == ""


MAP: dict[str, Any] = {
    "path": ".",
    "files": 12,
    "events": 9,
    "counts": {"silent": 2, "verdicts": 1, "decisions": 1, "unread": 3, "uncovered": 1},
    "open": {
        "silent": [{"file": "app/billing/refunds.py", "functions": ["Refunds.refund", "clean"]}],
        "verdicts": ["refund.decided"],
        "decisions": [{"file": "app/billing/refunds.py", "functions": ["Refunds.eligible"]}],
        "unread": ["refund.amount", "refund.sent.reason", "refund.reason"],
        "copied": [{"validate": "amount > 0", "events": ["refund", "refund.decided"]}],
        "uncovered": [
            {"file": "app/billing/rules.py", "functions": ["matches"], "covered_by": ["refund"]}
        ],
    },
    "directories": [{"path": "app/", "events": 9, "open": 8}],
    "immaterial": [
        {"path": "app/templatetags/", "reason": "formatting for templates", "functions": 7},
        {"params": ["refund.user_agent"], "reason": "context: who asked", "dismissed": 1},
    ],
    # What `--full` adds, which a run after the first scopes by.
    "breakdown": [
        {
            "file": "app/billing/refunds.py",
            "functions": [
                {"name": "decide", "line": 30, "end": 40, "logs": [{"event": "refund.decided"}]}
            ],
            "top": [{"event": "refund.sent", "line": 50}],
            "silent": [
                {"name": "Refunds.refund", "line": 8, "end": 14},
                {"name": "clean", "line": 20, "end": 25},
            ],
            "decisions": [{"name": "Refunds.eligible", "line": 42, "end": 46}],
        },
        {
            "file": "app/billing/rules.py",
            "uncovered": [{"name": "matches", "line": 3, "end": 9, "covered_by": "refund"}],
        },
    ],
}


@pytest.fixture
def mapped(logika: Project, on_path: Path) -> Path:
    """The stand-in `logika` prints `map.json` for `logika map --json`, and
    fails as a broken map would while there is none."""
    found = on_path.parent / "map.json"
    (on_path.parent / STAND_IN).write_text(
        "import pathlib, sys\n"
        f"found = pathlib.Path({str(found)!r})\n"
        "if sys.argv[1:3] == ['map', '--json']:  # `--full` or not: the breakdown is there\n"
        "    if found.is_file():\n"
        "        print(found.read_text(encoding='utf-8'), end='')\n"
        "    else:\n"
        "        print('logika.json: the ledger does not parse', file=sys.stderr)\n"
        "        sys.exit(3)\n",
        encoding="utf-8",
    )
    found.write_text(json.dumps(MAP), encoding="utf-8")
    return found


def test_the_instrument_subround_splits_the_code_and_starts_from_the_map(
    logika: Project, mapped: Path
) -> None:
    started = start(logika, "logika.instrument")
    (agent,) = started["agents"]
    assert agent["type"] == "logika-instrument" and agent["one per"] == "each area of the code"
    assert started["brief"] == ".nock/nock docs logika.instrument"
    brief = nock(logika.root, "docs", "logika.instrument").stdout
    assert "logika-instrument" in brief and "logika map" in brief
    material = Path(started["material"]["instrument"]).read_text(encoding="utf-8")
    assert (
        "12 files, 9 events; open: 2 silent, 1 verdicts, 1 decisions, 3 unread, 1 uncovered; "
        "immaterial: 7 "
        "functions and 1 param, as `logika.json`'s `config.immaterial` names them." in material
    )
    assert "this is the first run, and it looks at the whole repository" in material
    assert "?" not in material.split("# Directories")[0]
    assert "- app/: 9 events, 8 open" in material
    for item in (
        "silent app/billing/refunds.py Refunds.refund",
        "silent app/billing/refunds.py clean",
        "verdicts refund.decided",
        "decisions app/billing/refunds.py Refunds.eligible",
        "unread refund: amount, reason",
        "unread refund.sent: reason",
        "uncovered app/billing/rules.py matches, covered by refund",
        "copied refund, refund.decided: amount > 0",
    ):
        assert f"- {item}\n" in material
    begun = json.loads(
        (Path(started["material"]["instrument"]).parent / "run.json").read_text(encoding="utf-8")
    )
    assert begun["open"] == {
        "silent": 2,
        "verdicts": 1,
        "decisions": 1,
        "unread": 3,
        "uncovered": 1,
    }


def test_the_instrument_subround_is_due_once_the_map_s_open_items_grew_by_5(
    logika: Project, mapped: Path
) -> None:
    fit = logika.root / ".nock" / "shared" / "rounds" / "toolbox.fit" / "2026-01-01"
    fit.mkdir(parents=True)
    (fit / "record.json").write_text(
        json.dumps({"subround": "toolbox.fit", "summary": "set up", "changes": [],
                    "finished": "2026-01-01T00:00:00Z"}), encoding="utf-8"
    )  # fmt: skip
    begun = copy.deepcopy(MAP)
    begun["counts"] = {"silent": 2, "verdicts": 1, "decisions": 1, "unread": 2, "uncovered": 0}
    mapped.write_text(json.dumps(begun), encoding="utf-8")
    instrument = subround(logika, "logika.instrument")
    assert instrument.measure()["value"] == 4 and instrument.due() == ""
    grown = copy.deepcopy(MAP)
    grown["counts"] = {"silent": 9, "verdicts": 2, "decisions": 0, "unread": 2, "uncovered": 1}
    mapped.write_text(json.dumps(grown), encoding="utf-8")
    due = subround(logika, "logika.instrument").due()
    assert due == "5 of 5 more open items in logika map in what Instrument looks at", due


def test_after_the_first_run_an_instrument_run_looks_only_at_what_changed_since(
    logika: Project, mapped: Path
) -> None:
    started = start(logika, "logika.instrument")
    (logika.root / started["write"][0]).write_text("# The run\n", encoding="utf-8")
    refunds = logika.root / "app" / "billing" / "refunds.py"
    refunds.parent.mkdir(parents=True)
    refunds.write_text("".join(f"line {number}\n" for number in range(1, 61)), encoding="utf-8")
    git(logika.root, "add", "-A")
    git(logika.root, "commit", "-qm", "Refunds")
    record = {
        "subround": "logika.instrument",
        "summary": "Refunds are logged.",
        "changes": [
            {
                "kind": "instrumentation",
                "target": "refund",
                "why": "refunds logged nothing",
                "expect": "refund on every refund",
            }
        ],
    }
    finished = submit(logika, record)
    assert finished.returncode == 0, finished.stdout + finished.stderr

    unchanged = start(logika, "logika.instrument")
    material = Path(unchanged["material"]["instrument"]).read_text(encoding="utf-8")
    assert f"The last run ended at {git(logika.root, 'rev-parse', '--short', 'HEAD')}" in material
    assert f"Logika-Instrument: {started['run']}" in material
    assert "0 files" in material and "# Directories" not in material
    assert "None in what this run looks at." in material
    (logika.root / unchanged["write"][0]).write_text("# The run\n", encoding="utf-8")
    quiet = {"subround": "logika.instrument", "summary": "Nothing changed.", "changes": []}
    assert submit(logika, quiet).returncode == 0

    # Line 11 sits in Refunds.refund, line 50 logs refund.sent at the top level, and a new
    # rule judges refund: those items, and neither clean nor decide's refund.decided.
    lines = refunds.read_text(encoding="utf-8").splitlines(keepends=True)
    lines[10] = "changed\n"
    lines[49] = "changed too\n"
    refunds.write_text("".join(lines), encoding="utf-8")
    ledger = copy.deepcopy(LEDGER)
    ledger["rules"].append(
        {"on": "refund.order_id", "expect": ["checkout.order_id"], "within": "1d"}
    )
    write_ledger(logika, ledger)
    git(logika.root, "commit", "-qam", "Refunds change")
    again = start(logika, "logika.instrument")
    material = Path(again["material"]["instrument"]).read_text(encoding="utf-8")
    assert "2 files" in material and "2 events declared or judged differently" in material
    listed = [
        line for line in material.split("# Open items")[1].splitlines() if line.startswith("- ")
    ]
    assert listed == [
        "- silent app/billing/refunds.py Refunds.refund",
        "- unread refund: amount, reason",
        "- unread refund.sent: reason",
        "- uncovered app/billing/rules.py matches, covered by refund",
        "- copied refund, refund.decided: amount > 0",
    ], material


def test_the_instrument_material_says_when_the_map_fails(logika: Project, mapped: Path) -> None:
    mapped.unlink()
    started = start(logika, "logika.instrument")
    material = Path(started["material"]["instrument"]).read_text(encoding="utf-8")
    assert (
        "`logika map --json` exited 3: logika.json: the ledger does not parse: run it yourself."
        in material
    )
    assert "this is the first run, and it looks at the whole repository" in material
