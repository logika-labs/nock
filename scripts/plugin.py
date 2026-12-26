"""Check nock's plugin for coding agents (`plugins/nock`) against what
Anthropic's and OpenAI's directories and Antigravity's marketplace ask of it,
and write the ZIP OpenAI's portal takes. Anthropic's directory, Claude Code
and Codex read the plugin from this public repository through the
marketplace at `.claude-plugin/marketplace.json`; skills.sh finds its skill
through that marketplace too; Antigravity installs it from the repository
(`agy plugin install`), reading `.antigravity-plugin/plugin.json`. Nothing is
uploaded or submitted. Standard library only.

    python3 scripts/plugin.py [--out DIRECTORY]
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = Path("plugins/nock")
MARKETPLACE = Path(".claude-plugin/marketplace.json")
# What a skills-only submission to OpenAI may not carry, and Claude Code's
# and Antigravity's plugin components this plugin does not use.
FORBIDDEN = (
    "hooks",
    "hooks.json",
    ".mcp.json",
    "mcp_config.json",
    "rules",
    ".app.json",
    "commands",
    "agents",
    "bin",
    ".lsp.json",
    "CLAUDE.md",
)
SKIPPED = (".DS_Store", "Thumbs.db", "desktop.ini")
# OpenAI's limits on the listing fields, in characters.
LIMITS = {"displayName": 30, "shortDescription": 30, "longDescription": 4000, "developerName": 80}
MINIMUM_SIDE, MAXIMUM_SIDE = 48, 4096
# What Antigravity's marketplace requires of a manifest, and how many suggested prompts it shows.
ANTIGRAVITY_REQUIRED = ("name", "displayName", "description", "version", "logo", "author")
SUGGESTED_PROMPTS = 3
FRONTMATTER = re.compile(
    r"\A---\nname: (?P<name>[a-z0-9-]+)\ndescription: (?P<description>.+)\n---\n"
)
# OpenAI asks that a skill read the same whichever agent runs it.
AGENT_NAMES = re.compile(r"\b(Claude|Codex|ChatGPT)\b")
# Zip entries carry a timestamp; a fixed one makes the archive a function of the files alone.
EPOCH = (2026, 1, 1, 0, 0, 0)


def png_size(path: Path) -> tuple[int, int] | None:
    """A PNG's width and height from its header, or None when the file is no PNG."""
    head = path.read_bytes()[:24]
    if len(head) < 24 or not head.startswith(b"\x89PNG\r\n\x1a\n") or head[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", head[16:24])
    return width, height


class Plugin:
    """The plugin directory, its four manifests and the marketplace that lists it."""

    def __init__(self, path: Path, marketplace: Path | None = None) -> None:
        self.path = path
        self.marketplace = marketplace
        self.claude: dict[str, Any] = json.loads(
            (path / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
        )
        self.codex: dict[str, Any] = json.loads(
            (path / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8")
        )
        antigravity = path / ".antigravity-plugin" / "plugin.json"
        self.antigravity: dict[str, Any] | None = (
            json.loads(antigravity.read_text(encoding="utf-8")) if antigravity.is_file() else None
        )

    def image_problems(self, field: str, value: object) -> list[str]:
        if not isinstance(value, str) or not value.startswith("./"):
            return [f"{field} is a ./ path inside the plugin, not {value!r}"]
        path = self.path / value
        if not path.is_file():
            return [f"{field} names {value}, which is not in the plugin"]
        size = png_size(path)
        if size is None:
            return [f"{field} {value} is no PNG"]
        width, height = size
        if width != height or not MINIMUM_SIDE <= width <= MAXIMUM_SIDE:
            return [
                f"{field} {value} is {width}x{height}: square, "
                f"{MINIMUM_SIDE} to {MAXIMUM_SIDE} pixels a side"
            ]
        return []

    def marketplace_problems(self) -> list[str]:
        if self.marketplace is None:
            return []
        listing = json.loads(self.marketplace.read_text(encoding="utf-8"))
        entries = [
            entry
            for entry in listing.get("plugins", [])
            if entry.get("name") == self.claude.get("name")
        ]
        if len(entries) != 1:
            return [f"the marketplace does not list {self.claude.get('name')} exactly once"]
        source = (self.marketplace.parent.parent / entries[0].get("source", "")).resolve()
        if source != self.path.resolve():
            return [f"the marketplace's source {entries[0].get('source')!r} is not the plugin"]
        return []

    def antigravity_problems(self) -> list[str]:
        if self.antigravity is None:
            return [".antigravity-plugin/plugin.json is missing"]
        found = [
            f".antigravity-plugin/plugin.json has no {key}"
            for key in ANTIGRAVITY_REQUIRED
            if not self.antigravity.get(key)
        ]
        for key in ("name", "version", "description", "license", "author"):
            if self.antigravity.get(key) != self.claude.get(key):
                found.append(f"the Antigravity manifest differs in {key}")
        prompts: list[str] = self.antigravity.get("suggestedPrompts") or []
        if len(prompts) > SUGGESTED_PROMPTS:
            found.append(f"suggestedPrompts has {len(prompts)}, over {SUGGESTED_PROMPTS}")
        if self.antigravity.get("logo"):
            found += self.image_problems("antigravity logo", self.antigravity["logo"])
        return found

    def skill_problems(self) -> list[str]:
        skills = sorted((self.path / "skills").glob("*/SKILL.md"))
        if not skills:
            return ["no skill in skills/<name>/SKILL.md"]
        found: list[str] = []
        for skill in skills:
            name = skill.relative_to(self.path).as_posix()
            text = skill.read_text(encoding="utf-8")
            header = FRONTMATTER.match(text)
            if not header or header["name"] != skill.parent.name:
                found.append(f"{name} opens with `name: {skill.parent.name}` and a description")
            elif len(header["description"]) > 1024:
                found.append(f"{name}'s description is over 1024 characters")
            if agent := AGENT_NAMES.search(text):
                found.append(f"{name} names {agent[0]}; a skill reads the same in every agent")
        return found

    def problems(self) -> list[str]:
        """What keeps the plugin from either directory's submission, empty when nothing does."""
        found: list[str] = []
        cursor = self.path / ".cursor-plugin" / "plugin.json"
        if not cursor.is_file():
            found.append(".cursor-plugin/plugin.json is missing")
        else:
            manifest = json.loads(cursor.read_text(encoding="utf-8"))
            for key in ("name", "version"):
                if manifest.get(key) != self.claude.get(key):
                    found.append(f"the Cursor manifest differs in {key}")
            if manifest.get("skills") != "./skills/" or manifest.get("logo") != "assets/logo.png":
                found.append("check the Cursor skills and logo paths")
        for key in ("name", "version", "description", "author", "license"):
            if not self.claude.get(key):
                found.append(f".claude-plugin/plugin.json has no {key}")
            if self.claude.get(key) != self.codex.get(key):
                found.append(f"the manifests differ in {key}")
        interface: dict[str, Any] = self.codex.get("interface") or {}
        for key, limit in LIMITS.items():
            text = interface.get(key)
            if not isinstance(text, str) or not text.strip():
                found.append(f"interface.{key} is missing")
            elif len(text) > limit:
                found.append(f"interface.{key} is {len(text)} characters, over {limit}")
        if not isinstance(interface.get("capabilities"), list):
            found.append("interface.capabilities is a list ([] for none)")
        if not interface.get("category"):
            found.append("interface.category is missing")
        for prompt in interface.get("defaultPrompt") or []:
            if len(prompt) > 128:
                found.append(f"a defaultPrompt is over 128 characters: {prompt!r}")
        found += self.image_problems("interface.logo", interface.get("logo"))
        found += self.image_problems("interface.composerIcon", interface.get("composerIcon"))
        found += self.image_problems("icon", self.claude.get("icon"))
        found += self.antigravity_problems()
        for name in FORBIDDEN:
            if (self.path / name).exists():
                found.append(f"{name} is in the plugin, which is skills only")
        if not (self.path / "LICENSE").is_file():
            found.append("LICENSE is missing")
        readme = self.path / "README.md"
        prose = (
            re.sub(
                r"^```.*?^```",
                "",
                readme.read_text(encoding="utf-8"),
                flags=re.MULTILINE | re.DOTALL,
            )
            if readme.is_file()
            else ""
        )
        if len(prose.split()) < 40:
            found.append("README.md is missing or under 40 words outside its code blocks")
        return found + self.skill_problems() + self.marketplace_problems()

    def archive(self, out: Path) -> Path:
        """The ZIP for OpenAI's portal at OUT/<name>-<version>.zip: every file of the
        plugin but the system files, under one top-level directory named after it."""
        out.mkdir(parents=True, exist_ok=True)
        name = self.claude["name"]
        target = out / f"{name}-{self.claude['version']}.zip"
        # By the entries' own names: Windows' paths sort ignoring case.
        files = sorted(
            (
                (path.relative_to(self.path).as_posix(), path)
                for path in self.path.rglob("*")
                if path.is_file() and path.name not in SKIPPED and "__MACOSX" not in path.parts
            ),
            key=lambda pair: pair[0],
        )
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zipped:
            for relative, path in files:
                entry = zipfile.ZipInfo(f"{name}/{relative}", EPOCH)
                entry.compress_type = zipfile.ZIP_DEFLATED
                entry.external_attr = 0o644 << 16
                zipped.writestr(entry, path.read_bytes())
        return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--out",
        default="dist/plugins",
        help="the directory the ZIP goes into, from the repository's root",
    )
    arguments = parser.parse_args()
    plugin = Plugin(ROOT / PLUGIN, ROOT / MARKETPLACE)
    if found := plugin.problems():
        raise SystemExit(
            f"{PLUGIN} is not ready to submit:\n" + "\n".join(f"- {problem}" for problem in found)
        )
    print(plugin.archive(ROOT / arguments.out))


if __name__ == "__main__":
    main()
