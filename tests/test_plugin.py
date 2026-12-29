"""`scripts/plugin.py` and the plugin it checks (`plugins/nock`): ready for
both directories and Antigravity's marketplace as committed, its images nock's own icon, what either
directory refuses found, and the ZIP for OpenAI's portal the plugin alone
under one directory, the same bytes each time."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import struct
import subprocess
import sys
import zipfile
import zlib
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "nock"


def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("plugin", ROOT / "scripts" / "plugin.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def copy(tmp_path: Path) -> Path:
    plugin = tmp_path / "nock"
    shutil.copytree(PLUGIN, plugin)
    return plugin


def edit(
    plugin: Path,
    manifest: str,
    change: dict[str, object],
    interface: dict[str, object] | None = None,
) -> None:
    path = plugin / manifest / "plugin.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(change)
    if interface is not None:
        data["interface"].update(interface)
    path.write_text(json.dumps(data), encoding="utf-8")


def pixels(path: Path) -> list[list[tuple[int, int, int]]]:
    """An 8-bit RGB PNG's rows of pixels, unfiltered."""
    data = path.read_bytes()
    width, height, depth, color = struct.unpack(">IIBB", data[16:26])
    assert (depth, color) == (8, 2), "an opaque 8-bit RGB PNG"
    chunks, position = b"", 8
    while position < len(data):
        (length,) = struct.unpack(">I", data[position : position + 4])
        if data[position + 4 : position + 8] == b"IDAT":
            chunks += data[position + 8 : position + 8 + length]
        position += 12 + length
    raw, stride, rows, previous = zlib.decompress(chunks), width * 3, [], bytearray(width * 3)
    for row in range(height):
        start = row * (stride + 1)
        kind, line = raw[start], bytearray(raw[start + 1 : start + 1 + stride])
        for index in range(stride):
            left = line[index - 3] if index >= 3 else 0
            up, corner = previous[index], previous[index - 3] if index >= 3 else 0
            if kind == 1:
                line[index] = (line[index] + left) & 0xFF
            elif kind == 2:
                line[index] = (line[index] + up) & 0xFF
            elif kind == 3:
                line[index] = (line[index] + (left + up) // 2) & 0xFF
            elif kind == 4:
                guess = left + up - corner
                nearest = min(
                    (abs(guess - left), 0, left),
                    (abs(guess - up), 1, up),
                    (abs(guess - corner), 2, corner),
                )
                line[index] = (line[index] + nearest[2]) & 0xFF
        rows.append([tuple(line[x * 3 : x * 3 + 3]) for x in range(width)])
        previous = line
    return rows  # type: ignore[return-value]


def test_the_committed_plugin_is_ready_for_both_directories() -> None:
    plugin = script()
    assert plugin.Plugin(PLUGIN, ROOT / ".claude-plugin" / "marketplace.json").problems() == []


def test_its_images_are_nocks_icon_on_a_white_square() -> None:
    """The n of web/site/favicon.svg at 80% on white, as apple-touch-icon.png
    draws it: its black, pink and cyan where the drawing puts each."""
    svg = (ROOT / "web" / "site" / "favicon.svg").read_text(encoding="utf-8")
    pink, cyan, black = (
        tuple(int(fill[index : index + 2], 16) for index in (1, 3, 5))
        for fill in re.findall(r'fill="(#[0-9a-f]{6})"', svg)
    )
    white = (255, 255, 255)
    # In the drawing's 32-unit square: a stem of the black n, of the pink one
    # offset up-left alone, of the cyan one offset down-right alone, the margin.
    expected = {(10.6, 18): black, (7, 12): pink, (14.5, 26): cyan, (1, 1): white, (31, 31): white}
    for name, side in (("logo.png", 512), ("icon.png", 120)):
        rows = pixels(PLUGIN / "assets" / name)
        assert len(rows) == side and len(rows[0]) == side, name
        for (x, y), color in expected.items():
            column, row = (round(side * (0.1 + 0.8 * unit / 32)) for unit in (x, y))
            found = rows[row][column]
            assert len(found) == len(color) and all(
                abs(a - b) <= 2 for a, b in zip(found, color)
            ), (
                name,
                x,
                y,
                found,
                color,
            )


def test_manifests_that_disagree_or_break_openais_limits_are_found(tmp_path: Path) -> None:
    plugin = copy(tmp_path)
    edit(
        plugin,
        ".codex-plugin",
        {"version": "9.9.9"},
        {"shortDescription": "x" * 31, "capabilities": None},
    )
    assert script().Plugin(plugin).problems() == [
        "the manifests differ in version",
        "interface.shortDescription is 31 characters, over 30",
        "interface.capabilities is a list ([] for none)",
    ]


def test_an_image_that_is_not_square_or_missing_is_found(tmp_path: Path) -> None:
    plugin = copy(tmp_path)
    shutil.copy(ROOT / "web" / "site" / "og.jpg", plugin / "assets" / "logo.png")
    edit(plugin, ".codex-plugin", {}, {"composerIcon": "./assets/none.png"})
    assert script().Plugin(plugin).problems() == [
        "interface.logo ./assets/logo.png is no PNG",
        "interface.composerIcon names ./assets/none.png, which is not in the plugin",
        "icon ./assets/logo.png is no PNG",
        "antigravity logo ./assets/logo.png is no PNG",
    ]


def test_an_antigravity_manifest_that_disagrees_or_lacks_its_fields_is_found(
    tmp_path: Path,
) -> None:
    plugin = copy(tmp_path)
    path = plugin / ".antigravity-plugin" / "plugin.json"
    antigravity = json.loads(path.read_text(encoding="utf-8"))
    del antigravity["displayName"]
    antigravity["version"] = "9.9.9"
    antigravity["suggestedPrompts"] = ["a", "b", "c", "d"]
    path.write_text(json.dumps(antigravity), encoding="utf-8")
    assert script().Plugin(plugin).problems() == [
        ".antigravity-plugin/plugin.json has no displayName",
        "the Antigravity manifest differs in version",
        "suggestedPrompts has 4, over 3",
    ]
    path.unlink()
    assert script().Plugin(plugin).problems() == [".antigravity-plugin/plugin.json is missing"]


def test_hooks_an_mcp_server_or_a_skill_naming_one_agent_are_found(tmp_path: Path) -> None:
    plugin = copy(tmp_path)
    (plugin / "hooks").mkdir()
    (plugin / ".mcp.json").write_text("{}", encoding="utf-8")
    (plugin / "hooks.json").write_text("{}", encoding="utf-8")
    skill = plugin / "skills" / "nock-setup" / "SKILL.md"
    skill.write_text(skill.read_text(encoding="utf-8") + "\nTell Claude.\n", encoding="utf-8")
    assert script().Plugin(plugin).problems() == [
        "hooks is in the plugin, which is skills only",
        "hooks.json is in the plugin, which is skills only",
        ".mcp.json is in the plugin, which is skills only",
        "skills/nock-setup/SKILL.md names Claude; a skill reads the same in every agent",
    ]


def test_a_marketplace_that_does_not_point_at_the_plugin_is_found(tmp_path: Path) -> None:
    plugin = copy(tmp_path)
    marketplace = tmp_path / ".claude-plugin" / "marketplace.json"
    marketplace.parent.mkdir()
    listing = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    marketplace.write_text(json.dumps(listing), encoding="utf-8")
    assert script().Plugin(plugin, marketplace).problems() == [
        "the marketplace's source './plugins/nock' is not the plugin"
    ]
    listing["plugins"][0]["source"] = "./nock"
    marketplace.write_text(json.dumps(listing), encoding="utf-8")
    assert script().Plugin(plugin, marketplace).problems() == []


def test_the_zip_holds_the_plugin_alone_under_one_directory_the_same_each_time(
    tmp_path: Path,
) -> None:
    plugin = copy(tmp_path)
    (plugin / ".DS_Store").write_bytes(b"\0")
    module = script()
    first = module.Plugin(plugin).archive(tmp_path / "one")
    second = module.Plugin(plugin).archive(tmp_path / "two")
    assert first.name == "nock-0.1.0.zip"
    assert first.read_bytes() == second.read_bytes()
    with zipfile.ZipFile(first) as zipped:
        assert zipped.namelist() == [
            "nock/.antigravity-plugin/plugin.json",
            "nock/.claude-plugin/plugin.json",
            "nock/.codex-plugin/plugin.json",
            "nock/.cursor-plugin/plugin.json",
            "nock/LICENSE",
            "nock/README.md",
            "nock/assets/icon.png",
            "nock/assets/logo.png",
            "nock/skills/nock-setup/SKILL.md",
        ]


def test_the_script_writes_the_zip_where_asked_and_prints_its_path(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, ROOT / "scripts" / "plugin.py", "--out", str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == str(tmp_path / "nock-0.1.0.zip")


def test_cursor_can_load_the_public_repository_as_a_single_plugin() -> None:
    root = ROOT
    manifest = ".cursor-plugin/plugin.json"
    entry = json.loads((root / manifest).read_text(encoding="utf-8"))
    plugin = root / "plugins/nock"
    nested = json.loads((plugin / manifest).read_text(encoding="utf-8"))
    assert entry == dict(
        nested, skills="./plugins/nock/skills/", logo="plugins/nock/assets/logo.png"
    )
    assert (root / entry["logo"]).is_file()
    assert list((root / entry["skills"]).glob("*/SKILL.md")) == [
        plugin / "skills/nock-setup/SKILL.md"
    ]


def test_cursor_marketplace_and_bundle(tmp_path: Path) -> None:
    listing = ROOT / ".cursor-plugin" / "marketplace.json"
    assert script().Plugin(PLUGIN, listing).problems() == []
    entry = json.loads(listing.read_text(encoding="utf-8"))["plugins"][0]
    assert entry["version"] == script().Plugin(PLUGIN).claude["version"]
    plugin = copy(tmp_path)
    edit(plugin, ".cursor-plugin", {"skills": "missing"})
    assert script().Plugin(plugin).problems() == ["check the Cursor skills and logo paths"]
