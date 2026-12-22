"""A stand-in for `claude -p` in the seat nock dispatches, the sharer: a real
process that does what a scripted session would, in the directory it was
started in, and writes a transcript where Claude Code would. It will not
start with its permissions bypassed, and, like Claude Code in `dontAsk`,
refuses and reports a call no allow rule covers (FAKE_TRY is one more call to
attempt). It reads the authors and hands back the vetted summary
(FAKE_SHARE, or a stock one; `nothing` hands back nothing). FAKE_LOG
collects what it was asked."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

BYPASS = (
    "--dangerously-skip-permissions",
    "--allow-dangerously-skip-permissions",
    "bypassPermissions",
)
# What Claude Code refused this session, as its `result` line reports it.
DENIED: list[dict[str, object]] = []
ALLOWED: list[str] = []
DENIED_RULES: list[str] = []


def flags(arguments: list[str]) -> list[str]:
    """The seat's allow rules, refusing a session that could bypass them;
    the command line goes to FAKE_ARGUMENTS for a test to read."""
    assert not any(argument in BYPASS for argument in arguments), arguments
    assert arguments[arguments.index("--permission-mode") + 1] == "dontAsk", arguments
    if os.environ.get("FAKE_ARGUMENTS"):
        Path(os.environ["FAKE_ARGUMENTS"]).write_text(json.dumps(arguments), encoding="utf-8")
    return listed(arguments, "--allowedTools")


def listed(arguments: list[str], flag: str) -> list[str]:
    """The rules after `flag`, up to the next flag."""
    if flag not in arguments:
        return []
    start = arguments.index(flag) + 1
    end = next(index for index in range(start, len(arguments)) if arguments[index].startswith("--"))
    return arguments[start:end]


def allows(command: str) -> bool:
    """Claude Code's rules, as far as the fake needs them: a deny rule's `*`
    matches anything and wins; an allow rule is a prefix."""
    for rule in DENIED_RULES:
        if rule.startswith("Bash(") and fnmatch.fnmatchcase(command, rule[len("Bash(") : -1]):
            return False
    for rule in ALLOWED:
        if rule.startswith("Bash(") and rule.endswith(":*)"):
            prefix = rule[len("Bash(") : -len(":*)")]
            if command == prefix or command.startswith(prefix + " "):
                return True
        elif rule == f"Bash({command})":
            return True
    return False


def run(*arguments: str) -> subprocess.CompletedProcess[str]:
    """A Bash call: run when a rule allows it, refused (and reported) when not."""
    shown = " ".join(arguments)
    if not allows(shown):
        DENIED.append({"tool_name": "Bash", "tool_input": {"command": shown}})
        return subprocess.CompletedProcess(list(arguments), 1, "", "Permission denied")
    return subprocess.run(list(arguments), capture_output=True, text=True, encoding="utf-8")


def finish(text: str) -> None:
    print(json.dumps({"type": "result", "result": text, "permission_denials": DENIED}), flush=True)


def write_transcript(session: str, prompt: str) -> None:
    root = (
        Path(os.environ["CLAUDE_CONFIG_DIR"])
        / "projects"
        / re.sub(r"[^A-Za-z0-9]", "-", os.getcwd())
    )
    root.mkdir(parents=True, exist_ok=True)
    moment = datetime.now(timezone.utc).isoformat()
    records = [
        {
            "type": "user",
            "timestamp": moment,
            "cwd": os.getcwd(),
            "message": {"role": "user", "content": prompt[:200]},
        },
        {
            "type": "assistant",
            "timestamp": moment,
            "message": {
                "id": "m1",
                "model": "claude-test",
                "usage": {"input_tokens": 10, "output_tokens": 5},
                "content": [],
            },
        },
    ]
    (root / f"{session}.jsonl").write_text(
        "\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8"
    )


def main() -> int:
    arguments = sys.argv[1:]
    ALLOWED.extend(flags(arguments))
    DENIED_RULES.extend(listed(arguments, "--disallowedTools"))
    resumed = "--resume" in arguments
    session = arguments[arguments.index("--resume" if resumed else "--session-id") + 1]
    prompt = arguments[-1]
    if os.environ.get("FAKE_LOG"):
        with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as log:
            said = {"role": os.environ.get("NOCK_ROLE"), "session": session, "resumed": resumed}
            log.write(json.dumps({**said, "prompt": prompt}) + "\n")
    if os.environ.get("FAKE_TRY"):
        run(*json.loads(os.environ["FAKE_TRY"]))
    if os.environ.get("NOCK_ROLE") == "sharer":
        assert "NOTHING TO SHARE:" in prompt
        authors = run("git", "log", "--format=%an %ae")
        assert authors.returncode == 0, authors.stderr
        write_transcript(session, prompt)
        text = os.environ.get("FAKE_SHARE", "Early days, vetted.")
        finish("" if text == "nothing" else text)
        return 0
    raise SystemExit(f"no seat for role {os.environ.get('NOCK_ROLE')!r}")


if __name__ == "__main__":
    sys.exit(main())
