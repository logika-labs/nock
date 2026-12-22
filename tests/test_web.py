"""nock.dev, in `web/`: the one page and the legal pages, built from `web/`."""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from nock.compat import removeprefix
from nock.project import Project
from nock.rounds import skill_of
from nock.status import Standing

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def built(site: Path) -> dict[str, str]:
    """Build into `site`; every page by the address it is served at."""
    subprocess.run([sys.executable, WEB / "build.py", "--site", site], check=True)
    pages = {}
    for path in site.rglob("*.html"):
        folder = "/".join(["", *path.parent.relative_to(site).parts, ""]).replace("//", "/")
        pages[folder if path.name == "index.html" else folder + path.name] = path.read_text(
            encoding="utf-8"
        )
    return pages


def ids(text: str) -> set[str]:
    return set(re.findall(r'id="([^"]+)"', text))


def test_every_link_between_pages_lands_and_no_page_forwards_anywhere(tmp_path: Path) -> None:
    pages = built(tmp_path)
    for url, text in pages.items():
        assert 'http-equiv="refresh"' not in text and "location.replace" not in text, url
        assert 'content="noindex"' not in text, url
        for href in re.findall(r'href="([^"]+)"', text):
            if href.startswith("#"):
                assert href[1:] in ids(text), (url, href)
            elif href.endswith((".svg", ".png", ".ico")):
                assert (WEB / "site" / href.lstrip("/")).is_file(), (url, href)
            elif href.startswith("/") and not href.endswith((".css", ".woff2", ".js")):
                path, _, anchor = href.partition("#")
                assert path in pages, (url, href)
                assert not anchor or anchor in ids(pages[path]), (url, href)
    assert "/about/" not in pages


def test_the_site_is_one_page_beside_the_legal_pages_with_one_picture_and_no_video(
    tmp_path: Path,
) -> None:
    pages = built(tmp_path)
    assert sorted(pages) == ["/", "/privacy/", "/terms/"]
    home = pages["/"]
    assert "{{" not in home
    for tag in ("<video", "<picture", "<iframe"):
        assert tag not in home, tag
    # The one picture is the art of Logika's section, in it, described for whoever cannot see it.
    images = re.findall(r"<img [^>]*>", home)
    assert len(images) == 1 and 'src="/fishing.webp"' in images[0]
    assert re.search(r'alt="[^"]{20,}"', images[0])
    assert home.split('id="logika"')[1].split("</section>")[0].count("<img ") == 1
    sections = re.findall(r'<section class="[^"]*" id="([^"]+)"', home)
    assert sections == ["idea", "start", "rounds", "logika"]
    menu = home.split('<nav class="menu"')[1].split("</nav>")[0]
    assert re.findall(r'href="([^"]+)"', menu) == [
        "/#idea",
        "/#start",
        "/#rounds",
        "https://github.com/logika-labs/nock",
    ]
    assert "uvx nock init" in home and '<script src="/tabs.js" defer></script>' in home
    assert not (WEB / "landing").exists() and not (WEB / "videos").exists()
    shipped = {
        path.relative_to(WEB / "site").as_posix()
        for path in (WEB / "site").rglob("*")
        if path.suffix in {".png", ".jpg", ".webp", ".mp4", ".webm", ".vtt"}
    }
    assert shipped == {
        "og.jpg",
        "favicon-16.png",
        "favicon-32.png",
        "apple-touch-icon.png",
        "fishing.webp",
    }


def test_reflection_is_three_example_rounds_in_four_steps(tmp_path: Path) -> None:
    home = built(tmp_path)["/"]
    rounds = home.split('id="rounds"')[1].split("</section>")[0]
    assert '<span class="label">Reflection</span>' in rounds
    assert rounds.index('class="rounds-head"') < rounds.index('role="tablist"')
    tabs = re.findall(r'data-tab="(\w+)" aria-selected="(\w+)">([^<]+)<', rounds)
    assert tabs == [
        ("toolbox", "true", "Toolbox"),
        ("audit", "false", "Audit"),
        ("fuzz", "false", "Fuzz"),
    ]
    panels = dict(
        re.findall(
            r'<div class="round" data-panel="(\w+)" data-panel-for="rounds"[^>]*>(.*?)\n  </div>\n',
            rounds,
            re.S,
        )
    )
    assert list(panels) == [name for name, _, _ in tabs]
    # Each example is the same four steps: due, the agents' work, the report, what follows.
    # The subround nock says is due and its skill, the skill the owner runs, the plan it prints.
    started = {
        "toolbox": ("toolbox.improve", "nock-toolbox-improve", "nock-toolbox", "toolbox"),
        "audit": ("audit.security", "nock-audit-security", "nock-audit", "audit"),
        "fuzz": ("fuzz.api", "nock-fuzz-api", "nock-fuzz", "fuzz"),
    }
    for name, panel in panels.items():
        labels = re.findall(r'<span class="label">(\d) · (\w+)</span>', panel)
        assert labels == [("1", "Due"), ("2", "Work"), ("3", "Report"), ("4", "After")], name
        assert panel.count('<li class="step">') == 4 and panel.count("<h3>") == 4, name
        subround, skill, run, plan = started[name]
        assert (
            f'<span class="hook">nock: due — {subround}; offer the human `/{skill}`,'
            " never start one unasked.</span>"
            f'<span class="you">/{run}</span>'
        ) in panel, name
        assert f'<span class="tool"><b>Bash</b>(.nock/nock reflect {plan})</span>' in panel, name
        assert '<div class="report">' in panel.split("3 · Report")[1].split("4 · After")[0], name
        for example in re.findall(r'<span class="who">([^<]+)</span>', panel):
            assert example.startswith("Example · "), (name, example)
    assert "rounds-all" not in rounds


def test_after_reflection_a_section_says_nock_was_built_for_logika(tmp_path: Path) -> None:
    home = built(tmp_path)["/"]
    section = home.split('id="logika"')[1].split("</section>")[0]
    assert '<h2 id="logika-title">nock was built for Logika.</h2>' in section
    assert "observability and analytics for coding agents" in section
    assert section.index('<img class="logika-art"') < section.index('class="logika-words"')
    assert re.findall(
        r'<a class="button primary" href="https://logika\.host/\?[^"]*">Check it out</a>', section
    )


def test_the_due_line_the_page_shows_is_the_one_nock_says(project: Project) -> None:
    home = (WEB / "home.html").read_text(encoding="utf-8")
    shown = re.findall(
        r'<span class="hook">nock: due — ([a-z.]+); [^<]*`(/[a-z-]+)`[^<]*</span>', home
    )
    assert len(shown) == 4
    for subround, skill in shown:
        line = Standing(project).line({subround: {"skill": skill}})
        assert f'<span class="hook">{line}</span>' in home


def test_the_idea_and_get_started_are_short_under_a_tldr_switch_and_full_without(
    tmp_path: Path,
) -> None:
    home = built(tmp_path)["/"]
    assert '<script src="/tldr.js" defer></script>' in home
    for name in ("idea", "start"):
        section = home.split(f'id="{name}"')[1].split("</section>")[0]
        assert f'data-tldr-section="{name}"' in section and 'role="switch"' in section
        assert section.index('<div class="brief">') < section.index('<div class="long">')
    glance = home.split('<ul class="glance">')[1].split("</ul>")[0]
    assert re.findall(r"<li><strong>([^<]+)</strong>", glance) == [
        "One command.",
        "A record.",
        "A memory.",
        "Reflection.",
    ]
    assert home.count("uvx nock init</code>") >= 2


def test_the_close_repeats_the_heros_buttons_and_opens_a_floater_asking_for_a_note(
    tmp_path: Path,
) -> None:
    home = built(tmp_path)["/"]
    hero = home.split('class="hero-b"')[1].split("</section>")[0]
    close = home.split('class="card close"')[1].split("</section>")[0]
    buttons = re.compile(r'<a class="button[^>]*>[^<]*</a>')
    assert buttons.findall(close) == buttons.findall(hero) != []
    assert '<button type="button" class="ask" popovertarget="tell-us">tell us</button>' in close
    floater = close.split('<div class="floater" id="tell-us" popover>')[1].split("</div>")[0]
    assert "whenever you ask it to" in floater and "<code>" not in floater
    assert floater.count("<p>") == 1
    assert (
        '<button type="button" class="shut" popovertarget="tell-us"'
        ' popovertargetaction="hide" aria-label="Close">×</button>'
    ) in floater
    assert (
        "MIT license. Standard-library Python 3.8 or newer, no dependencies, no account."
        " For Claude Code, Codex, Cursor and Gemini."
    ) in close


def test_every_command_round_and_skill_the_page_names_is_nocks(tmp_path: Path) -> None:
    home = html.unescape(re.sub(r"<[^>]+>", " ", built(tmp_path)["/"]))
    listed = subprocess.run(
        [sys.executable, "-m", "nock", "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        # Nothing of the caller's but what Windows' Python cannot start without.
        env={"PYTHONPATH": str(ROOT / "src"), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")},
    ).stdout
    commands = set(re.findall(r"^  ([a-z]+) ", listed, re.M))
    assert {"check", "reflect", "status", "docs", "query", "report", "init"} <= commands
    # Besides nock's own, a command the page itself defines as its example of a project's tool.
    defined = set(re.findall(r"@nock\.command\([^)]*\)\s+def ([a-z_]+)\(", home))
    assert defined == {"failures"}
    named = re.findall(r"\.nock/nock ([a-z]+)", home)
    assert named and set(named) <= commands | defined, set(named) - commands - defined
    rounds = ROOT / "src" / "nock" / "rounds"
    for name in re.findall(r"\.nock/nock reflect ([a-z.]+)", home):
        assert (rounds / name.replace(".", "/")).is_dir(), name
    skills = {
        each
        for path in rounds.glob("*/*")
        for each in (skill_of(path.parent.name), skill_of(path.parent.name, path.name))
        if each is not None
    }
    for skill in re.findall(r"(?<![\w.])/([a-z][a-z-]+)(?![\w/.])", home):
        assert skill in skills, skill


def test_every_link_to_logika_says_it_is_nock_devs_and_where_it_was(tmp_path: Path) -> None:
    pages = built(tmp_path)
    texts = [*pages.values(), (tmp_path / "llms.txt").read_text(encoding="utf-8")]
    links = [
        html.unescape(link)
        for text in texts
        for link in re.findall(r'(?:href="|\]\()(https://(?:[a-z]+\.)?logika\.host[^")]*)', text)
    ]
    assert len(links) >= 2
    places = []
    for link in links:
        tagged = re.fullmatch(
            r"https://logika\.host/[a-z/]*\?utm_source=nock\.dev&utm_medium=referral"
            r"&utm_content=([a-z]+(?:-[a-z]+)*)",
            link,
        )
        assert tagged, link
        places.append(tagged.group(1))
    assert len(set(places)) == len(places), places


def test_no_page_or_source_names_a_community_channel(tmp_path: Path) -> None:
    pages = built(tmp_path)
    sources = [
        WEB / "build.py",
        WEB / "layout.html",
        WEB / "README.md",
        ROOT / "README.md",
        WEB / "home.html",
        *(ROOT / "src" / "nock" / "docs").rglob("*.md"),
    ]
    for text in [*pages.values(), *(path.read_text(encoding="utf-8") for path in sources)]:
        assert not re.search(r"telegram|t\.me/", text, re.I)


def test_the_legal_pages_show_their_summary_or_their_unchanged_full_text(
    tmp_path: Path,
) -> None:
    pages = built(tmp_path)
    style = (WEB / "site" / "style.css").read_text(encoding="utf-8")
    assert '[data-tldr="on"] .full, [data-tldr="off"] .plain { display: none; }' in style
    for name in ("privacy", "terms"):
        text = pages[f"/{name}/"]
        title = (WEB / "legal" / f"{name}.md").read_text(encoding="utf-8").splitlines()[0]
        title = removeprefix(title, "# ")
        assert "<h1" in text and title in text
        assert "{{" not in text
        assert "github.com/logika-labs/nock/blob/main//" not in text
        head = text.split('<div class="legal-head">')[1].split('<section class="plain"')[0]
        assert head.index("<h1") < head.index('role="switch"')
        assert text.index('class="legal-head"') < text.index('class="plain"')
        assert text.index('class="plain"') < text.index('class="full"')
        assert "nock.legal.tldr" in text.split("</head>")[0]
        full = html.unescape(re.sub(r"<[^>]+>", "", text.split('<section class="full"')[1]))
        for line in (WEB / "legal" / f"{name}.md").read_text(encoding="utf-8").splitlines()[2:]:
            words = re.sub(
                r"[`*\[\]]|\(mailto:[^)]*\)|\(http[^)]*\)|\(/[^)]*\)|^[-|#\d. ]+", "", line
            )
            for phrase in re.findall(r"[A-Za-z][A-Za-z ,;]{24,}", words)[:2]:
                assert phrase in full, (name, phrase)
    privacy = (WEB / "legal" / "privacy.md").read_text(encoding="utf-8")
    assert "local storage" in privacy and "keeps nothing in your browser" not in privacy
    for url in pages:
        text = pages[url]
        assert 'href="/privacy/"' in text and 'href="/terms/"' in text
        # The canonical link names the page itself; nothing in the head loads from elsewhere.
        head = re.sub(r'<link rel="canonical"[^>]*>', "", text.split("<body")[0])
        assert not re.search(r'(?:href|src)="https://(?!github\.com/)', head), url


def test_the_sitemap_lists_every_page_at_its_canonical_address_with_its_date(
    tmp_path: Path,
) -> None:
    pages = built(tmp_path)
    sitemap = (tmp_path / "sitemap.xml").read_text(encoding="utf-8")
    listed = re.findall(r"<loc>https://nock\.dev(/[^<]*)</loc>", sitemap)
    assert sorted(listed) == sorted(pages) and len(set(listed)) == len(listed)
    assert len(re.findall(r"<lastmod>\d{4}-\d\d-\d\d</lastmod>", sitemap)) == len(pages)
    assert (tmp_path / "robots.txt").read_text(encoding="utf-8") == (
        "User-agent: *\nAllow: /\n\nSitemap: https://nock.dev/sitemap.xml\n"
    )
    for url, text in pages.items():
        head = text.split("</head>")[0]
        assert re.findall(r'<link rel="canonical" href="([^"]+)">', head) == [
            f"https://nock.dev{url}"
        ], url
        assert "noindex" not in head, url


def jpeg_size(data: bytes) -> tuple[int, int]:
    """A baseline or progressive JPEG's width and height, from its start-of-frame segment."""
    assert data[:2] == b"\xff\xd8"
    at = 2
    while at < len(data):
        marker, length = data[at + 1], int.from_bytes(data[at + 2 : at + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2):
            height = int.from_bytes(data[at + 5 : at + 7], "big")
            return int.from_bytes(data[at + 7 : at + 9], "big"), height
        at += 2 + length
    raise AssertionError("no start-of-frame segment")


def test_every_page_is_previewed_by_its_own_title_description_and_address_with_the_site_image(
    tmp_path: Path,
) -> None:
    pages = built(tmp_path)
    for url, text in pages.items():
        head = text.split("</head>")[0]
        meta = {
            name: html.unescape(content)
            for name, content in re.findall(
                r'<meta (?:property|name)="((?:og|twitter):[^"]+)" content="([^"]*)">', head
            )
        }
        title = html.unescape(re.findall(r"<title>([^<]*)</title>", head)[0])
        description = html.unescape(
            re.findall(r'<meta name="description" content="([^"]*)">', head)[0]
        )
        assert meta["og:title"] == meta["twitter:title"] == title, url
        assert meta["og:description"] == description, url
        assert meta["og:url"] == f"https://nock.dev{url}", url
        assert meta["og:image"] == "https://nock.dev/og.jpg", url
        assert (meta["og:image:width"], meta["og:image:height"]) == ("1200", "630"), url
        assert meta["og:image:alt"] and meta["twitter:image:alt"] == meta["og:image:alt"], url
        assert meta["twitter:card"] == "summary_large_image", url


def test_nock_is_named_by_its_one_line_wherever_it_is_summed_up(tmp_path: Path) -> None:
    tagline = "A toolbox your coding agents build for themselves."
    title = "nock: a toolbox your coding agents build for themselves"
    home = built(tmp_path)["/"]
    assert f"<title>{title}</title>" in home
    assert f'<meta name="twitter:title" content="{title}">' in home
    assert f'<meta name="description" content="{tagline} ' in home
    assert f'<h1 id="hero-title">{tagline}</h1>' in home
    software = json.loads(
        re.findall(r'<script type="application/ld\+json">([^<]*)</script>', home)[1]
    )
    assert software["description"] == tagline
    summary = (tmp_path / "llms.txt").read_text(encoding="utf-8").split("\n> ", 1)[1]
    assert summary.startswith(f"{tagline} ")
    assert (ROOT / "README.md").read_text(encoding="utf-8").split("\n")[2] == tagline


def test_the_preview_image_is_committed_at_1200_by_630_and_small() -> None:
    image = WEB / "site" / "og.jpg"
    assert jpeg_size(image.read_bytes()) == (1200, 630)
    assert image.stat().st_size < 1_000_000


def test_every_description_fits_a_search_result(tmp_path: Path) -> None:
    for url, text in built(tmp_path).items():
        description = html.unescape(
            re.findall(r'<meta name="description" content="([^"]*)">', text)[0]
        )
        assert 0 < len(description) <= 160, (url, len(description))


def test_every_page_carries_json_ld_naming_its_maker_and_the_landing_page_nock(
    tmp_path: Path,
) -> None:
    pages = built(tmp_path)
    for url, text in pages.items():
        found = re.findall(r'<script type="application/ld\+json">([^<]*)</script>', text)
        data = [json.loads(each) for each in found]
        assert data[0]["@type"] == "Organization" and data[0]["name"] == "Parallel Labs, S.L.", url
        assert all(each["@context"] == "https://schema.org" for each in data)
        assert [each["@type"] for each in data[1:]] == (
            ["SoftwareApplication"] if url == "/" else []
        ), url
    software = json.loads(
        re.findall(r'<script type="application/ld\+json">([^<]*)</script>', pages["/"])[1]
    )
    assert software["license"] == "https://opensource.org/licenses/MIT"
    assert software["offers"]["price"] == 0 and software["isAccessibleForFree"] is True


def test_the_legal_pages_name_the_company_in_full_and_nothing_built_carries_a_telephone_number(
    tmp_path: Path,
) -> None:
    pages = built(tmp_path)
    identity = (
        'Parallel Labs, S.L. ("we", "us"), a Spanish company, NIF B05585526'
        " (VAT ESB05585526), with registered office at Calle Calabria 171, 5\u00ba-3\u00aa,"
        " 08015 Barcelona, Spain, registered in the Registro Mercantil de Barcelona,"
        " hoja B-664202, inscripci\u00f3n 1\u00aa"
    )
    for url in ("/terms/", "/privacy/"):
        assert identity in html.unescape(re.sub(r"<[^>]+>", "", pages[url])), url
    # The company is reached by email alone.
    texts = {
        **pages,
        **{path.name: path.read_text(encoding="utf-8") for path in tmp_path.glob("*.txt")},
        **{path.name: path.read_text(encoding="utf-8") for path in tmp_path.glob("*.xml")},
    }
    for name, text in texts.items():
        assert not re.search(r"telephone|tel:|\+\d[\d\s().-]{7,}\d", text, re.I), name


def test_llms_txt_links_every_page_with_a_line_and_resolves_to_built_pages(
    tmp_path: Path,
) -> None:
    pages = built(tmp_path)
    text = (tmp_path / "llms.txt").read_text(encoding="utf-8")
    lines = text.splitlines()
    assert lines[0] == "# nock" and lines[2].startswith("> ")
    assert [line for line in lines if line.startswith("## ")] == [
        "## Start",
        "## Legal",
        "## Optional",
    ]
    for line in (line for line in lines if line.startswith("- ")):
        assert re.match(r"- \[[^\]]+\]\(https://[^)]+\): \S", line), line
    links = re.findall(r"\]\((https://[^)]+)\)", text)
    ours = [removeprefix(link, "https://nock.dev") for link in links if "nock.dev" in link]
    for path in ours:
        assert path in pages or (tmp_path / path.lstrip("/")).is_file(), path
    assert set(pages) <= set(ours)
