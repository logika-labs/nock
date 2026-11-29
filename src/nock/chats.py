"""The studio's chat: the owner's conversations with a headless agent in the
project, from the button beside the studio's settings. Each answer is a run
(`runs.Runs`, kind `chat`, seat `chatter`: it reads and changes nothing),
continued turn by turn in the chat's own session; a chat whose session is
gone continues in a new one, briefed with what was said.

Tidy up is a chat too: an agent (`tidier`) puts the topics in order by
writing events in the store, which land as one commit when it ends; Undo
reverts that commit.

Chats are the owner's conversations, not the project's records: they are
kept on this machine, in `.nock/local/chats/ID.json`, never committed."""

from __future__ import annotations

import re
import shutil
import threading
import uuid
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nock.errors import ConflictError, Error, NotFoundError, UsageError
from nock.git import GitError
from nock.sessions import find_transcript
from nock.shared import kind_of
from nock.templates import Library
from nock.utils import now, read_json, write_json
from nock.views import Views

if TYPE_CHECKING:
    from nock.project import Project
    from nock.runs import Runs

BRIEFS = Path(__file__).resolve().parent / "briefs"
CHATTER = "chatter"
TIDIER = "tidier"
# What the owner's message starting a Tidy up says.
TIDY_REQUEST = (
    "Tidy up the topics: set where each stands, put them in the order they need me,"
    " and describe what drifted."
)
# How much of a chat a new session reads, in characters: its end.
TRANSCRIPT_LIMIT = 60_000
# How long a chat's title is, from its first words.
TITLE = 60


class Kind(StrEnum):
    CHAT = "chat"
    TIDY = "tidy"


# Who answers in each kind of chat.
ROLES = {Kind.CHAT: CHATTER, Kind.TIDY: TIDIER}


def transcript(messages: list[dict[str, Any]]) -> str:
    """A chat's messages as a new session reads them: its end, when long."""
    said = "\n\n".join(
        f"**{'Owner' if entry['author'] == 'owner' else 'Agent'}:** {entry.get('text') or '(no answer)'}"
        for entry in messages
    )
    return said if len(said) <= TRANSCRIPT_LIMIT else "…" + said[-TRANSCRIPT_LIMIT:]


def activity(events: list[dict[str, Any]]) -> list[str]:
    """The tools a turn ran, a line each."""
    return [
        f"{event['name']}: {event['summary']}" if event.get("summary") else str(event["name"])
        for event in events
        if event["kind"] == "tool"
    ]


def written(events: list[dict[str, Any]]) -> str:
    """What a turn said so far."""
    return "\n\n".join(event["text"].strip() for event in events if event["kind"] == "text")


def doing(events: list[dict[str, Any]]) -> str:
    """The tool a turn runs now; empty while it thinks or writes."""
    if events and events[-1]["kind"] == "tool":
        return activity(events[-1:])[0]
    return ""


def attachment_name(name: str) -> str:
    """A file's name as kept: its last part, nothing that walks out of a folder."""
    base = Path(name.replace("\\", "/")).name.strip() or "file"
    return re.sub(r"[^\w.\- ]", "_", base)[:120] or "file"


class Chats:
    """The chats kept on this machine; each answer is a run."""

    def __init__(self, project: Project, runs: Runs) -> None:
        self.project = project
        self.runs = runs
        self.directory = project.local / "chats"
        self.lock = threading.RLock()

    # --- the store ------------------------------------------------------------

    def path(self, identifier: str) -> Path:
        if not re.fullmatch(r"[0-9a-f-]{8,64}", identifier):
            raise NotFoundError(f"no chat {identifier}")
        return self.directory / f"{identifier}.json"

    def load(self, identifier: str) -> dict[str, Any]:
        path = self.path(identifier)
        if not path.is_file():
            raise NotFoundError(f"no chat {identifier}")
        return read_json(path)

    def save(self, chat: dict[str, Any]) -> None:
        chat["updated"] = now()
        write_json(self.path(chat["id"]), chat)

    def running(self, chat: dict[str, Any]) -> bool:
        return bool(chat.get("run")) and self.runs.live(chat["run"]) is not None

    def listing(self) -> list[dict[str, Any]]:
        """Every chat in a line, the latest first: its title (its first words),
        when it was last written in, whether its agent is answering."""
        rows = []
        for path in self.directory.glob("*.json") if self.directory.is_dir() else []:
            try:
                chat = read_json(path)
            except Error:
                continue
            first = next((entry["text"] for entry in chat["messages"] if entry.get("text")), "")
            rows.append(
                {
                    "id": chat["id"],
                    "kind": chat["kind"],
                    "title": chat.get("title") or " ".join(first.split())[:TITLE] or "New chat",
                    "summary": chat.get("summary") or "",
                    "created": chat["created"],
                    "updated": chat["updated"],
                    "messages": len(chat["messages"]),
                    "running": self.running(chat),
                }
            )
        rows.sort(key=lambda row: row["updated"], reverse=True)
        return rows

    def search(self, query: str) -> list[str]:
        """The chats holding every word searched for, in their title, summary
        or messages, as the list orders them."""
        wanted = query.lower().split()
        if not wanted:
            return []
        found = []
        for row in self.listing():
            try:
                messages = self.load(row["id"])["messages"]
            except Error:
                continue
            said = " ".join(
                [row["title"], row["summary"], *(entry.get("text") or "" for entry in messages)]
            ).lower()
            if all(word in said for word in wanted):
                found.append(row["id"])
        return found

    def shown(self, identifier: str) -> dict[str, Any]:
        """A chat as the page shows it: its messages, and the answer being written."""
        chat = self.load(identifier)
        events = self.runs.live(chat["run"]) if chat.get("run") else None
        live = (
            {"text": written(events), "activity": activity(events), "doing": doing(events)}
            if events is not None
            else None
        )
        return {**chat, "running": events is not None, "live": live}

    # --- talking ----------------------------------------------------------------

    def send(
        self, identifier: str | None, text: str, files: list[Path] | None = None
    ) -> dict[str, Any]:
        """The owner's message, with the files it carries (moved beside the
        chat), in a new chat without `identifier`; its answer starts at once,
        in the background."""
        files = files or []
        if not text.strip() and not files:
            raise UsageError("the message is empty")
        with self.lock:
            if identifier is None:
                chat = self.create(Kind.CHAT)
            else:
                chat = self.load(identifier)
                if chat["kind"] == Kind.TIDY:
                    raise UsageError("a Tidy up chat takes no messages: start a new chat")
                if self.running(chat):
                    raise ConflictError("the agent is still answering: wait for it, or stop it")
            said: dict[str, Any] = {"author": "owner", "text": text.strip(), "moment": now()}
            if files:
                said["attachments"] = self.attach(chat["id"], files, said["moment"])
            chat["messages"].append(said)
            self.start(chat)
        return self.shown(chat["id"])

    def attach(self, identifier: str, files: list[Path], stamp: str) -> list[dict[str, Any]]:
        """Files moved beside the chat, in a folder of their message's own."""
        label = re.sub(r"[^0-9A-Za-z]", "", stamp)
        folder, number = self.directory / identifier / label, 2
        while folder.exists():
            folder, number = self.directory / identifier / f"{label}-{number}", number + 1
        folder.mkdir(parents=True)
        kept = []
        for source in files:
            target = folder / attachment_name(source.name)
            shutil.move(source, target)
            with target.open("rb") as handle:
                kind = kind_of(target.name, handle.read(65536))
            kept.append(
                {
                    "name": target.name,
                    "type": kind,
                    "bytes": target.stat().st_size,
                    "path": target.relative_to(self.directory / identifier).as_posix(),
                }
            )
        return kept

    def attachment(self, identifier: str, path: str) -> Path:
        """One of the files a chat's messages carry; only those."""
        for said in self.load(identifier)["messages"]:
            for file in said.get("attachments") or []:
                if file["path"] == path:
                    return self.directory / identifier / path
        raise NotFoundError(f"chat {identifier} has no file {path}")

    def tidy(self) -> dict[str, Any]:
        """Tidy up: a new chat whose agent puts the topics in order; one at a time."""
        with self.lock:
            if self.runs.running("tidy", "topics") is not None:
                raise ConflictError("Tidy up is already under way")
            chat = self.create(Kind.TIDY)
            chat["title"] = "Tidy up"
            chat["messages"].append({"author": "owner", "text": TIDY_REQUEST, "moment": now()})
            self.start(chat)
        return self.shown(chat["id"])

    def create(self, kind: Kind) -> dict[str, Any]:
        moment = now()
        return {
            "id": str(uuid.uuid4()),
            "kind": str(kind),
            "session": None,
            "run": None,
            "title": "",
            "summary": "",
            "created": moment,
            "updated": moment,
            "messages": [],
        }

    def start(self, chat: dict[str, Any]) -> None:
        """The answer to the owner's last message, as a run: the chat's session
        resumed while Claude Code still has it, else a new one briefed with
        what was said."""
        kind = Kind(chat["kind"])
        said = self.heard(chat, chat["messages"][-1])
        previous = chat.get("session")
        resume = previous if previous and find_transcript(self.project.root, previous) else None
        library = Library(self.project.code_path("briefs"), BRIEFS)
        index = str(self.project.local / "views" / "index.md")
        if kind is Kind.TIDY:
            prompt = library.render("tidy.md", index=index)
        elif resume:
            prompt = said
        else:
            earlier = chat["messages"][:-1]
            prompt = library.render(
                "chat.md",
                message=said,
                index=index,
                transcript=transcript(earlier) if earlier else "",
            )
        run = self.runs.start(
            str(kind),
            "topics" if kind is Kind.TIDY else chat["id"],
            ROLES[kind],
            prompt,
            chat.get("title") or "Chat",
            "",
            resume=resume,
            then=lambda record: self.answered(chat["id"], record),
        )
        chat["run"] = run["id"]
        self.save(chat)

    def heard(self, chat: dict[str, Any], said: dict[str, Any]) -> str:
        """The owner's message as the agent reads it: the files it carries named
        by where they are, to read."""
        files = said.get("attachments") or []
        if not files:
            return said["text"]
        listed = "\n".join(
            f"- {self.directory / chat['id'] / file['path']} ({file['type']})" for file in files
        )
        return f"{said['text']}\n\nThe owner attached these files (read them):\n{listed}".strip()

    def answered(self, identifier: str, record: dict[str, Any]) -> None:
        """A turn ended: the agent's answer kept with what it ran; for Tidy up,
        the commit its writes landed in."""
        events = record.get("events") or []
        reply: dict[str, Any] = {
            "author": "agent",
            "moment": record.get("finished") or now(),
            "text": written(events) or record.get("said") or "",
            "activity": activity(events),
        }
        if record.get("problem"):
            reply["problem"] = record["problem"]
        with self.lock:
            chat = self.load(identifier)
            chat["messages"].append(reply)
            chat["session"] = record.get("session") or chat.get("session")
            if chat["kind"] == Kind.TIDY:
                # Its last message is the summary: what it said along the way is not.
                summary = (record.get("said") or reply["text"]).strip()
                chat["summary"] = " ".join(summary.split())[:300]
                chat["tidy"] = {"commit": record.get("commit")}
            self.save(chat)

    def stop(self, identifier: str) -> dict[str, Any]:
        chat = self.load(identifier)
        if chat.get("run"):
            self.runs.stop(chat["run"])
        return self.shown(identifier)

    def undo(self, identifier: str) -> dict[str, Any]:
        """Revert Tidy up's commit (`git revert`), when nothing since conflicts with it."""
        with self.lock:
            chat = self.load(identifier)
            done = chat.get("tidy") or {}
            if not done.get("commit"):
                raise UsageError("this chat committed nothing to undo")
            if done.get("reverted"):
                raise ConflictError("Tidy up was undone already")
            git = self.project.git
            with self.project.lock("shared"):
                try:
                    git("revert", "--no-edit", done["commit"])
                except GitError as error:
                    git("revert", "--abort", check=False)
                    raise ConflictError(
                        "Tidy up cannot be undone cleanly: what changed since touches the same"
                        f" topics — revert {done['commit'][:12]} by hand"
                        f" ({error.output.strip()[:200]})"
                    ) from error
                done["reverted"] = git("rev-parse", "HEAD")
            chat["tidy"] = done
            self.save(chat)
        Views(self.project).write()
        return self.shown(identifier)
