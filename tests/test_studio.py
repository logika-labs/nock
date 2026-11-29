"""The studio's page and what the owner does on it, through its API as the
page calls it: the tasks and their counts, a task whole, notes, Send (an
answer now: an agent waiting on its inbox, else one dispatched in the
background, its turn streamed), Accept and Reject, Done, the html blocks with
their bridge, where each chat stands, and the rounds' hints with Run, snooze and
settings; the page itself, the Topics and Timeline tabs."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from nock.project import Project

from .conftest import get, git, post
from .store import asset, compose, propose, reply, settle, submit, topics_in


def settled_run(page: str, identifier: str) -> dict[str, Any]:
    """A run, once it is no longer running."""
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        run = get(page, f"run/{identifier}")["run"]
        if run["status"] != "running":
            return run
        time.sleep(0.2)
    raise AssertionError("the run is still running")


def test_the_front_page_counts_active_tasks_and_what_waits_on_the_owner(
    project: Project, page: str
) -> None:
    root = project.root
    submit(root)
    propose(root)
    compose(root, "orders", [{"kind": "item", "item": "archive"}], summary="Orders, archived")
    front = get(page, "topics")
    assert front["word"] == "task" and front["words"] == "tasks"
    assert [entry["topic"] for entry in front["active"]] == ["orders"]
    assert {(entry["kind"], entry["topic"]) for entry in front["pending"]} == {
        ("proposal", "orders"),
        ("review", "orders"),
    }
    (task,) = front["tasks"]
    assert task["summary"] == "Orders, archived"
    assert [entry["slug"] for entry in task["items"]] == ["sqlite", "archive"]
    assert front["hints"][0]["protocol"] == "nock.fit"
    before = get(page, "stamp")["stamp"]
    topics_in(root).note("orders", {"item": "sqlite"}, "Fine")
    assert get(page, "stamp")["stamp"] != before


def test_a_task_whole_with_its_assets_review_and_html_bridge(project: Project, page: str) -> None:
    root = project.root
    submit(root)
    asset(root, "orders", "schema", "a\n", file_name="schema.sql")
    asset(root, "orders", "schema", "b\n", file_name="schema.sql")
    compose(
        root,
        "orders",
        [{"kind": "diff", "asset": "schema"}, {"kind": "html", "file": "flow.html"}],
        files={"flow.html": "<html><head></head><body><p>flow</p></body></html>"},
    )
    whole = get(page, "topic/orders")
    (schema,) = whole["assets"]
    assert [version["text"] for version in schema["versions"]] == ["a\n", "b\n"]
    with urllib.request.urlopen(page + schema["versions"][1]["address"].lstrip("/")) as response:
        assert response.read() == b"b\n"
    assert whole["review"]["versions"][0]["blocks"][1]["id"] == "b2"
    with urllib.request.urlopen(f"{page}api/html/orders/1/flow.html") as response:
        html = response.read().decode()
    assert "window.nock" in html and "<p>flow</p>" in html
    status, _ = post(page, "verdict", {"ref": "orders/sqlite", "verdict": "accepted"})
    assert status == 400


def test_a_note_and_send_reach_an_agent_waiting_on_its_inbox(project: Project, page: str) -> None:
    root = project.root
    submit(root)
    (project.local / "inbox-listening.json").write_text(json.dumps({"waiter": time.time() + 600}))
    status, noted = post(
        page,
        "note",
        {"topic": "orders", "on": {"item": "sqlite"}, "text": "Why?", "id": "0000aaaa"},
    )
    assert status == 200 and noted["note"]["id"] == "0000aaaa"
    status, sent = post(page, "send", {"topic": "orders", "text": "", "id": "1111bbbb"})
    assert status == 200 and sent["run"] == {"listening": True, "topic": "orders"}
    assert sent["message"]["notes"] == ["0000aaaa"]
    urged = json.loads((project.local / "inbox-now.json").read_text())
    assert urged == ["1111bbbb"]


def test_send_dispatches_an_answer_that_streams_and_replies_in_the_chat(
    project: Project, page: str, monkeypatch: Any
) -> None:
    root = project.root
    monkeypatch.setenv("FAKE_SHARED", str(root / ".nock" / "shared"))
    submit(root)
    status, sent = post(page, "send", {"topic": "orders", "text": "Backed up?"})
    assert status == 200 and sent["run"]["status"] == "running", sent
    run = settled_run(page, sent["run"]["id"])
    assert run["status"] == "done", run
    kinds = [event["kind"] for event in run["events"]]
    assert {"thinking", "tool", "result", "text"} <= set(kinds)
    thread = topics_in(root).topic("orders")["thread"]
    reply = thread[-1]
    assert reply["author"] == "agent" and reply["text"] == "You said: Backed up?"
    assert run["message"] == reply["id"] and reply["answers"] == sent["message"]["id"]
    assert git(root, "status", "--porcelain", "--", ".nock/shared") == ""
    # The next answer resumes the chat's session.
    status, again = post(page, "send", {"topic": "orders", "text": "And restores?"})
    assert settled_run(page, again["run"]["id"])["status"] == "done"
    log = json.loads((project.local / "runs-sessions.json").read_text())
    assert log["orders"]


def test_done_on_the_review_closes_the_task(project: Project, page: str) -> None:
    root = project.root
    submit(root)
    compose(root, "orders", [{"kind": "item", "item": "sqlite"}])
    status, done = post(page, "done", {"topic": "orders"})
    assert status == 200 and done == {"sent": False, "state": "done", "run": None}


def test_the_page_is_its_two_tabs_and_has_no_memory_view(project: Project, page: str) -> None:
    html = urllib.request.urlopen(page).read().decode()
    assert 'data-tab-link="topics"' in html and 'data-tab-link="timeline"' in html
    assert 'id="topics-tab"' in html and 'id="timeline-tab"' in html
    assert 'id="settings"' in html and 'id="alerts"' in html
    assert "memory" not in html.lower()
    status, _ = post(page, "memory", {"text": "- orders live in SQLite\n"})
    assert status == 404


def test_the_front_says_where_each_chat_stands(project: Project, page: str) -> None:
    root = project.root
    submit(root)
    (task,) = get(page, "topics")["tasks"]
    assert task["chat"] == {"messages": 0, "pending": False, "latest": None}
    topics_in(root).send("orders", "Why SQLite?", [])
    (task,) = get(page, "topics")["tasks"]
    assert task["chat"]["messages"] == 1 and task["chat"]["pending"]
    reply(root, "orders", "One file to back up.")
    (task,) = get(page, "topics")["tasks"]
    said = [
        entry
        for entry in get(page, "topic/orders")["topic"]["thread"]
        if entry["kind"] == "message"
    ]
    assert task["chat"] == {"messages": 2, "pending": False, "latest": said[-1]["id"]}


def test_a_round_runs_from_its_hint_and_is_snoozed_or_set(project: Project, page: str) -> None:
    status, started = post(page, "rounds/run", {"name": "nock.fit"})
    assert status == 200 and started["run"]["topic"] == "round-nock-fit"
    status, twice = post(page, "rounds/run", {"name": "nock.fit"})
    assert status == 400 and "running already" in twice["error"]
    run = settled_run(page, started["run"]["id"])
    assert run["status"] == "done", run
    assert "round-nock-fit" in topics_in(project.root).names()
    status, snoozed = post(page, "rounds/snooze", {"name": "audit.tests", "days": 3})
    assert status == 200 and snoozed["round"]["snooze_until"]
    status, changed = post(page, "rounds/set", {"name": "audit.tests", "threshold": 50})
    assert status == 200 and changed["round"]["measure"]["threshold"] == 50
    rounds = {row["protocol"]: row for row in get(page, "rounds")["rounds"]}
    assert rounds["audit.tests"]["measure"]["threshold"] == 50


def test_address_now_answers_a_message_left_waiting(
    project: Project, page: str, monkeypatch: Any
) -> None:
    root = project.root
    monkeypatch.setenv("FAKE_SHARED", str(root / ".nock" / "shared"))
    submit(root)
    status, refused = post(page, "answer", {"topic": "orders"})
    assert status == 400 and "no message of yours waits" in refused["error"]
    waiting = topics_in(root).send("orders", "Why SQLite?", [])
    (task,) = get(page, "topics")["tasks"]
    assert task["chat"]["pending"]
    status, started = post(page, "answer", {"topic": "orders"})
    assert status == 200 and started["run"]["status"] == "running"
    assert settled_run(page, started["run"]["id"])["status"] == "done"
    thread = topics_in(root).topic("orders")["thread"]
    assert thread[-1]["text"] == "You said: Why SQLite?"
    assert thread[-1]["author"] == "agent" and waiting["id"] != thread[-1]["id"]
    (task,) = get(page, "topics")["tasks"]
    assert not task["chat"]["pending"]


def uploaded(page: str, name: str, data: bytes) -> str:
    """A file dropped into a composer: its token."""
    request = urllib.request.Request(f"{page}api/upload?name={name}", data=data, method="POST")
    with urllib.request.urlopen(request) as response:
        return json.loads(response.read())["token"]


def test_withdraw_stops_the_answer_and_gives_the_message_back_to_edit(
    project: Project, page: str, monkeypatch: Any, tmp_path: Any
) -> None:
    root = project.root
    monkeypatch.setenv("FAKE_SHARED", str(root / ".nock" / "shared"))
    monkeypatch.setenv("FAKE_GATE", str(tmp_path / "never"))
    submit(root)
    post(page, "note", {"topic": "orders", "on": {"item": "sqlite"}, "text": "Why?"})
    token = uploaded(page, "plan.txt", b"the plan\n")
    status, sent = post(
        page, "send", {"topic": "orders", "text": "Backed up?", "attachments": [token]}
    )
    assert status == 200 and sent["run"]["status"] == "running", sent
    status, taken = post(page, "withdraw", {"topic": "orders"})
    assert status == 200, taken
    assert taken["text"] == "Backed up?"
    (file,) = taken["attachments"]
    assert file["name"] == "plan.txt" and file["bytes"] == 9
    assert get(page, f"run/{sent['run']['id']}")["run"]["status"] == "failed"
    topic = get(page, "topic/orders")["topic"]
    assert [entry for entry in topic["thread"] if entry["kind"] == "message"] == []
    assert [note["sent"] for note in topic["notes"]] == [None]
    status, again = post(page, "withdraw", {"topic": "orders"})
    assert status == 400 and "no message of yours waits" in again["error"]
    status, resent = post(
        page,
        "send",
        {"topic": "orders", "text": "Backed up daily?", "attachments": [file["token"]]},
    )
    assert status == 200 and resent["message"]["notes"] and resent["message"]["attachments"]


class Whisper(BaseHTTPRequestHandler):
    """A stand-in for a Whisper server: what it was sent, and its answer."""

    asked: list[dict[str, Any]] = []
    status = 200
    answer = b'{"text": " Orders live in Postgres. "}'

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        Whisper.asked.append({"path": self.path, "headers": dict(self.headers), "body": body})
        self.send_response(Whisper.status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(Whisper.answer)

    def log_message(self, format: str, *arguments: Any) -> None:
        pass


@pytest.fixture
def whisper() -> Iterator[str]:
    Whisper.asked, Whisper.status = [], 200
    server = ThreadingHTTPServer(("127.0.0.1", 0), Whisper)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def transcribe(page: str, audio: bytes) -> tuple[int, Any]:
    request = urllib.request.Request(
        f"{page}api/transcribe",
        data=audio,
        headers={"Content-Type": "audio/webm;codecs=opus"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def configure(page: str, settings: dict[str, str]) -> tuple[int, Any]:
    """The recorder's settings, saved from the gear's popover."""
    request = urllib.request.Request(
        f"{page}settings", data=json.dumps(settings).encode(), method="POST"
    )
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_a_recording_is_made_text_by_the_whisper_server_set_in_the_settings(
    project: Project, page: str, whisper: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    off = get(page, "topics")["transcription"]
    assert off["enabled"] is False and "transcribe_url" in off["hint"]
    status, refused = transcribe(page, b"audio")
    assert status == 400 and "transcribe_url" in refused["error"] and Whisper.asked == []
    html = urllib.request.urlopen(page).read().decode()
    assert 'id="transcription"' in html and 'name="transcribe_url"' in html

    status, wrong = configure(
        page,
        {"transcribe_url": whisper, "transcribe_model": "", "transcribe_key_variable": "sk-123"},
    )
    assert status == 400 and "never the key itself" in wrong["error"]
    status, saved = configure(
        page,
        {
            "transcribe_url": whisper,
            "transcribe_model": "",
            "transcribe_key_variable": "WHISPER_KEY",
        },
    )
    assert status == 200 and saved["transcribe_url"] == whisper
    assert f'transcribe_url = "{whisper}"' in (project.local / "config.toml").read_text()
    status, unset = transcribe(page, b"audio")
    assert status == 400 and "WHISPER_KEY" in unset["error"] and Whisper.asked == []
    monkeypatch.setenv("WHISPER_KEY", "sk-test")
    status, said = transcribe(page, b"OggS-recorded-audio")
    assert status == 200 and said == {"text": "Orders live in Postgres."}
    (asked,) = Whisper.asked
    assert asked["path"] == "/v1/audio/transcriptions"
    assert asked["headers"]["Authorization"] == "Bearer sk-test"
    body = asked["body"]
    assert b'name="model"\r\n\r\nwhisper-1\r\n' in body
    assert b'name="file"; filename="recording.webm"\r\nContent-Type: audio/webm\r\n\r\n' in body
    assert b"OggS-recorded-audio" in body
    assert get(page, "topics")["transcription"] == {"enabled": True}

    Whisper.status, Whisper.answer = 500, b'{"error": "model not loaded"}'
    status, failed = transcribe(page, b"audio")
    assert status == 400 and "answered 500" in failed["error"]
    assert "model not loaded" in failed["error"]


def asked_when_settled(page: str) -> dict[str, Any]:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        asked = get(page, "ask")["ask"]
        if not asked["running"]:
            return asked
        time.sleep(0.2)
    raise AssertionError("the question is still being answered")


def test_ask_answers_the_owner_s_question_naming_the_items_it_rests_on(
    project: Project, page: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    submit(project.root)
    assert get(page, "ask") == {"ask": None}
    status, empty = post(page, "ask", {"question": "  "})
    assert status == 400 and "empty" in empty["error"]
    status, started = post(page, "ask", {"question": "Where do orders live?"})
    assert status == 200 and started["ask"]["running"]
    assert started["ask"]["question"] == "Where do orders live?"
    asked = asked_when_settled(page)
    assert asked["answer"].startswith("Orders live in SQLite") and asked["items"] == [
        "orders/sqlite"
    ]
    monkeypatch.setenv("FAKE_ANSWER", "slow")
    post(page, "ask", {"question": "And refunds?"})
    status, twice = post(page, "ask", {"question": "And refunds?"})
    assert status == 400 and "running already" in twice["error"]
    status, cancelled = post(page, "ask/cancel", {})
    assert status == 200 and not cancelled["ask"]["running"]
    assert cancelled["ask"]["problem"].startswith("stopped")


def chat_when_answered(page: str, identifier: str) -> dict[str, Any]:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        chat = get(page, f"chat/{identifier}")
        if not chat["running"]:
            return chat
        time.sleep(0.2)
    raise AssertionError("the chat's agent is still answering")


def test_the_studio_s_chat_talks_with_an_agent_turn_by_turn_in_one_session(
    project: Project, page: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    submit(project.root)
    assert get(page, "chat") == {"chats": []}
    status, empty = post(page, "chat/send", {"text": " "})
    assert status == 400 and "empty" in empty["error"]
    token = uploaded(page, "plan.txt", b"the plan\n")
    status, shown = post(
        page, "chat/send", {"text": "Where do orders live?", "attachments": [token]}
    )
    assert status == 200 and shown["running"] and shown["kind"] == "chat"
    chat = chat_when_answered(page, shown["id"])
    owner, agent = chat["messages"]
    assert owner["attachments"][0]["name"] == "plan.txt"
    with urllib.request.urlopen(
        f"{page}api/chat/file/{chat['id']}/{owner['attachments'][0]['path']}"
    ) as response:
        assert response.read() == b"the plan\n"
    assert agent["author"] == "agent" and agent["text"].startswith(
        "You said: Where do orders live?"
    )
    assert "attached these files" in agent["text"]
    assert agent["activity"] == ["Bash: .nock/nock search orders"]
    # The next message resumes the chat's session, the message alone.
    status, _ = post(page, "chat/send", {"id": chat["id"], "text": "And refunds?"})
    assert status == 200
    chat = chat_when_answered(page, chat["id"])
    assert chat["messages"][-1]["text"] == "You said: And refunds?"
    (row,) = get(page, "chat")["chats"]
    assert row["title"] == "Where do orders live?" and row["messages"] == 4
    assert get(page, "chat/search/refunds")["chats"] == [chat["id"]]
    assert get(page, "chat/search/invoices")["chats"] == []
    # An answer under way shows as it is written, and stops.
    monkeypatch.setenv("FAKE_GATE", str(tmp_path / "never"))
    post(page, "chat/send", {"id": chat["id"], "text": "Slowly?"})
    status, busy = post(page, "chat/send", {"id": chat["id"], "text": "Again?"})
    assert status == 400 and "still answering" in busy["error"]
    live = get(page, f"chat/{chat['id']}")["live"]
    assert live is not None
    post(page, "chat/stop", {"id": chat["id"]})
    chat = chat_when_answered(page, chat["id"])
    assert chat["messages"][-1]["problem"].startswith("stopped")


def test_tidy_up_lands_as_one_commit_that_undo_reverts(project: Project, page: str) -> None:
    root = project.root
    submit(root)
    before = git(root, "rev-parse", "HEAD")
    status, shown = post(page, "chat/tidy", {})
    assert status == 200 and shown["kind"] == "tidy" and shown["title"] == "Tidy up"
    chat = chat_when_answered(page, shown["id"])
    commit = chat["tidy"]["commit"]
    assert commit and git(root, "rev-parse", "HEAD") == commit
    assert git(root, "rev-parse", f"{commit}^") == before
    assert chat["summary"].startswith("Put orders first.")
    assert topics_in(root).row("orders")["priority"] == 1
    status, sent = post(page, "chat/send", {"id": chat["id"], "text": "More?"})
    assert status == 400 and "takes no messages" in sent["error"]
    status, undone = post(page, "chat/undo", {"id": chat["id"]})
    assert status == 200 and undone["tidy"]["reverted"]
    assert "priority" not in topics_in(root).row("orders")
    status, twice = post(page, "chat/undo", {"id": chat["id"]})
    assert status == 400 and "undone already" in twice["error"]


def test_an_asset_version_s_views_lay_out_its_file_with_nock_s_look(
    project: Project, page: str
) -> None:
    root = project.root
    submit(root)
    logo = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8"><rect width="8" height="8"/></svg>'
    sizes = '<html><head><title>Sizes</title></head><body><img src="logo.svg" width="16"><img src="logo.svg" width="64"></body></html>'
    asset(
        root,
        "orders",
        "logo",
        logo,
        file_name="logo.svg",
        title="Logo",
        views={"sizes.html": sizes},
    )
    (logo_asset,) = get(page, "topic/orders")["assets"]
    (version,) = logo_asset["versions"]
    (view,) = version["views"]
    assert view == {
        "name": "sizes.html",
        "title": "Sizes",
        "address": "/api/view/orders/logo/1/sizes.html",
    }
    with urllib.request.urlopen(page + view["address"].lstrip("/")) as response:
        shown = response.read().decode()
    assert '<base href="/api/asset/orders/logo/1/">' in shown and "window.nock" in shown
    assert '<img src="logo.svg" width="64">' in shown
    with urllib.request.urlopen(f"{page}api/asset/orders/logo/1/logo.svg") as response:
        assert response.read().decode() == logo
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(f"{page}api/view/orders/logo/1/other.html")
    # A view the version does not hold is refused, as any file beside it no record names.
    folder = (
        root / ".nock" / "shared" / "topics" / "orders" / "assets" / "logo" / "versions" / "next"
    )
    folder.mkdir(parents=True)
    (folder / "logo.svg").write_text(logo)
    (folder / "asset.json").write_text(
        json.dumps(
            {"file": {"kind": "derived", "name": "logo.svg"}, "views": [{"name": "gone.html"}]}
        )
    )
    settled = settle(root)
    assert any("no view 'gone.html'" in problem for problem in settled.problems)
