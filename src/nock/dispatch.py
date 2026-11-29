"""The dispatcher: a fresh headless agent session launched with a brief, under
supervision, and read into telemetry when it ends. Each seat may do exactly
what its brief needs (`SEATS`); Claude Code refuses anything else, and the
refusals come back with the session."""

from __future__ import annotations

import json
import os
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from nock.errors import PolicyError
from nock.processes import Supervisor
from nock.project import PARENT_VARIABLE, ROLE_VARIABLE, SESSION_VARIABLE
from nock.sessions import Sessions, find_transcript
from nock.telemetry import UNRECORDED_VARIABLE

if TYPE_CHECKING:
    from nock.project import Project

# The longest brief a command line carries whole; a longer one waits in a file.
ARGUMENT_LIMIT = 100_000
# The variables of the parent Claude Code session a child must not inherit.
PARENT_SESSION_VARIABLES = (
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_CODE_CHILD_SESSION",
    "CLAUDE_CODE_SESSION_ATTENDED",
    "CLAUDE_CODE_MESSAGING_SOCKET",
    "CLAUDE_CODE_MESSAGING_TOKEN",
    "CLAUDE_PID",
)

# The flags that would lift Claude Code's permission checks: nock never passes
# them, and refuses an `agent.command` that does.
BYPASS = (
    "--dangerously-skip-permissions",
    "--allow-dangerously-skip-permissions",
    "bypassPermissions",
)
# The flags nock sets on every dispatch, which `agent.command` must not override.
PERMISSION_FLAGS = (
    "--permission-mode",
    "--allowedTools",
    "--allowed-tools",
    "--disallowedTools",
    "--disallowed-tools",
    "--tools",
    "--setting-sources",
)


def nock(path: str) -> str:
    """The rule letting a seat run one nock command, with any arguments."""
    return f"Bash(.nock/nock {path}:*)"


@dataclass(frozen=True)
class Seat:
    """What a dispatched agent may do. `tools` are the Claude Code tools it
    has at all; `allowed` the rules it runs unasked. Reading files in the
    directory it runs in needs no rule; everything else — editing a file,
    any other command, the network, a file outside — is refused."""

    tools: tuple[str, ...]
    allowed: tuple[str, ...]
    denied: tuple[str, ...] = ()
    """Rules refused even where `allowed` would let them through."""
    store: str = ""
    """`read` or `write`: what it may do in the store, `.nock/shared/`."""


READING = ("Read", "Grep", "Glob", "Bash")
# `git log` and `git show` read, but `--output` (or any abbreviation git
# accepts, down to `--ou`) writes their output to a file anywhere.
GIT_READING = ("Bash(git log:*)", "Bash(git show:*)")
GIT_WRITING = ("Bash(git * --ou*)",)
# What a seat may do in the store (`.nock/shared/`, in the main checkout, maybe
# outside the directory it runs in): read it and the topics' views, or write
# events and versions there too, which nock settles when the session ends.
READS, WRITES = "read", "write"
SEATS = {
    # Reads what identifies the project and answers in its last message.
    "sharer": Seat(READING, (GIT_READING[0],), GIT_WRITING),
    # The studio's answer now: answers the owner's message in a task's chat —
    # a reply, an item revised, a new version of an asset or of the review, a
    # change to the project's files — and checks it with the project's own
    # gate. It commits no code (the owner looks first) and runs nothing else
    # but the recipes of the task's assets, which the studio allows it one by
    # one (never a recipe it wrote).
    "answerer": Seat(
        (*READING, "Edit", "Write"),
        (
            nock("search"),
            nock("docs"),
            nock("check"),
            nock("test"),
            "Edit(./**)",
            "Write(./**)",
            *GIT_READING,
            "Bash(git diff:*)",
            "Bash(git status:*)",
        ),
        GIT_WRITING,
        WRITES,
    ),
    # The studio's Ask: answers the owner's question from the topics, the code
    # and its history, in its last message; changes nothing.
    "asker": Seat(READING, (nock("search"), nock("docs"), *GIT_READING), GIT_WRITING, READS),
    # The studio's chat: talks with the owner, reading what the asker reads;
    # changes nothing.
    "chatter": Seat(READING, (nock("search"), nock("docs"), *GIT_READING), GIT_WRITING, READS),
    # The studio's Tidy up: puts the topics in order by writing events in the
    # store (states, statuses, priorities, descriptions; never a verdict),
    # which land as one commit when it ends.
    "tidier": Seat(
        (*READING, "Write", "Edit"),
        (nock("search"), nock("docs"), *GIT_READING),
        GIT_WRITING,
        WRITES,
    ),
    # A reflection round the owner started from the studio: its lead runs
    # `nock reflect NAME`, dispatches the round's own subagents and submits;
    # nock's reading commands, the checks and the tests, edits in the project.
    "reflector": Seat(
        (*READING, "Edit", "Write", "Agent", "Task"),
        (
            nock("reflect"),
            nock("search"),
            nock("docs"),
            nock("query"),
            nock("status"),
            nock("check"),
            nock("test"),
            nock("gen"),
            nock("inbox"),
            "Bash(logika map:*)",
            "Bash(logika docs:*)",
            "Bash(logika check:*)",
            "Bash(logika test:*)",
            "Bash(logika replay:*)",
            "Edit(./**)",
            "Write(./**)",
            *GIT_READING,
            "Bash(git diff:*)",
            "Bash(git status:*)",
        ),
        GIT_WRITING,
        WRITES,
    ),
}


@dataclass
class Session:
    """A finished dispatched session: its id, its run, how it ended and its
    final message."""

    id: str
    run: int | None
    exit_code: int
    result: str | None
    log: Path
    denied: list[str]
    """What Claude Code refused the session: each tool and what it was asked."""


class Dispatcher:
    def __init__(self, project: Project) -> None:
        self.project = project

    def launch(
        self,
        role: str,
        brief: str,
        directory: Path,
        variables: dict[str, str] | None = None,
        deadline: float | None = None,
        resume: str | None = None,
        arguments: tuple[str, ...] = (),
        listener: Callable[[bytes], None] | None = None,
        stop: threading.Event | None = None,
        allowed: tuple[str, ...] = (),
    ) -> Session:
        """`resume` continues that session (`--resume`) instead of starting one;
        `arguments` go to Claude Code before the brief; `listener` and `stop`
        are the Supervisor's: the output as it comes, and a stop; `allowed`
        rules widen the seat for this launch alone (an asset's recipe)."""
        session = resume or str(uuid.uuid4())
        settings = self.project.configuration
        prompt, carried = self.carried(session, brief)
        command = [*self.command(role, (*carried, *allowed))]
        command += ["--resume", session] if resume else ["--session-id", session]
        command += list(arguments)
        model = str(settings.get("agent.model") or "")
        if model:
            command += ["--model", model]
        command += ["--", prompt]
        Sessions(self.project).note_dispatch(session, role)
        output = Supervisor(
            self.project,
            command,
            directory=directory,
            deadline=deadline or float(settings.get("agent.deadline")),
            silence=float(settings.get("agent.silence")),
            environment={**self.environment(session, role), **(variables or {})},
            session=session,
            listener=listener,
            stop=stop,
        ).run()
        transcript = find_transcript(self.project.root, session)
        if transcript is not None:
            Sessions(self.project).ingest(transcript)
        denied = denials(output.raw)
        if denied:
            with output.log.open("a") as log:
                log.write("".join(f"nock: Claude Code refused {line}\n" for line in denied))
        return Session(
            session, output.run, output.code, final_result(output.raw), output.log, denied
        )

    def command(self, role: str, allowed: tuple[str, ...] = ()) -> list[str]:
        """The agent's command line for a seat, up to its session and brief:
        headless, its tools and allow rules only, refusing the rest
        (`dontAsk`: nobody is there to answer a prompt). The project's and
        this checkout's Claude Code settings are not loaded, so the
        project's own allow rules never widen a seat; the user's are theirs."""
        seat = SEATS.get(role)
        if seat is None:
            raise PolicyError(f"nock dispatches no agent as {role!r}: seats are {', '.join(SEATS)}")
        base = [str(part) for part in self.project.configuration.get("agent.command")]
        lifted = [part for part in base if part in BYPASS or part.split("=")[0] in PERMISSION_FLAGS]
        if lifted:
            raise PolicyError(
                f"`agent.command` sets {', '.join(lifted)}: nock sets each seat's permissions"
                " itself and never bypasses them — take it out of .nock/config.toml"
            )
        return [
            *base,
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--permission-mode",
            "dontAsk",
            "--setting-sources",
            "user",
            "--strict-mcp-config",
            "--tools",
            ",".join(seat.tools),
            *(
                ["--allowedTools", *seat.allowed, *self.store_rules(seat), *allowed]
                if seat.allowed or allowed
                else []
            ),
            *(["--disallowedTools", *seat.denied] if seat.denied else []),
        ]

    def store_rules(self, seat: Seat) -> tuple[str, ...]:
        """Reading the store and the views; writing the store too."""
        shared = (self.project.root / ".nock" / "shared").resolve()
        views = (self.project.local / "views").resolve()
        cache = (self.project.local / "cache").resolve()
        if not seat.store:
            return ()
        reading = (f"Read(/{shared}/**)", f"Read(/{views}/**)", f"Read(/{cache}/**)")
        if seat.store == READS:
            return reading
        return (*reading, f"Write(/{shared}/**)", f"Edit(/{shared}/**)")

    def environment(self, session: str, role: str) -> dict[str, str]:
        environment = {
            key: value
            for key, value in os.environ.items()
            if key not in (*PARENT_SESSION_VARIABLES, UNRECORDED_VARIABLE, PARENT_VARIABLE)
        }
        environment[ROLE_VARIABLE] = role
        environment[SESSION_VARIABLE] = session
        dispatcher = self.project.writer()["session"]
        if dispatcher:
            environment[PARENT_VARIABLE] = dispatcher
        return environment

    def carried(self, session: str, brief: str) -> tuple[str, tuple[str, ...]]:
        """The prompt, and the rule to read the file a long brief waits in
        (in the main checkout, maybe outside the directory the seat runs in)."""
        if len(brief.encode()) <= ARGUMENT_LIMIT:
            return brief, ()
        path = self.project.local / "briefs" / f"{session}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(brief)
        return (
            f"Your brief is {len(brief.encode())} bytes, too long for a command line: read {path} in full before anything else.",
            (f"Read(/{path.resolve()})",),
        )


def final_result(stream: str) -> str | None:
    """The session's last word: the `result` line of a stream-json transcript."""
    for line in reversed(stream.splitlines()):
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict) and record.get("type") == "result":
            result = record.get("result")
            return result if isinstance(result, str) else None
    return None


def denials(stream: str) -> list[str]:
    """What Claude Code refused, from the `permission_denials` of a
    stream-json transcript's `result` line: each tool and what it was asked."""
    for line in reversed(stream.splitlines()):
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict) and record.get("type") == "result":
            found = record.get("permission_denials") or []
            return [denied(item) for item in found if isinstance(item, dict)]
    return []


def denied(item: dict[str, object]) -> str:
    asked = item.get("tool_input")
    if isinstance(asked, dict):
        asked = asked.get("command") or asked.get("file_path") or asked.get("pattern") or asked
    shown = asked if isinstance(asked, str) else json.dumps(asked)
    return f"{item.get('tool_name')}: {shown}"
