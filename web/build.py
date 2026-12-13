"""Build nock.dev into `site/`: the one page from `home.html`, and the legal pages from `legal/`, each
with its plain-words summary, every page set in `layout.html`; and what crawlers read beside them.
Standard library only.

    python3 web/build.py [--site DIRECTORY]
"""

from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
SITE = HERE / "site"
LAYOUT = HERE / "layout.html"
HOME = HERE / "home.html"
GITHUB = "https://github.com/logika-labs/nock"
REPOSITORY = GITHUB + "/blob/main/"
LOGIKA = "https://logika.host"
# Every link to Logika says where on nock.dev it was, so Logika's sign-up can count nock.dev's referrals:
# `{{ logika:PLACE }}` in home.html, PLACE short and kebab-case; the footer's is the page's name
# and `-footer`. The JSON-LD names Logika bare.
LOGIKA_PLACE = re.compile(r"\{\{ logika:([a-z]+(?:-[a-z]+)*) \}\}")


def logika(place: str) -> str:
    """Logika's address, tagged as a referral from `place` on nock.dev."""
    return f"{LOGIKA}/?utm_source=nock.dev&utm_medium=referral&utm_content={place}"


# nock's one line, everywhere it is named: the page's title, its description's first sentence,
# llms.txt's summary and the JSON-LD.
TAGLINE = "A toolbox your coding agents build for themselves."
# The line under it, as the hero says it.
ONE_LINE = "nock records what your agents do and turns it into custom tools and checks that streamline their work."
HOME_PAGE = (
    f"nock: {TAGLINE[0].lower()}{TAGLINE[1:-1]}",
    f"{TAGLINE} {ONE_LINE}",
)
# llms.txt's summary, a little longer than a search result's description.
SUMMARY = (
    f"{TAGLINE} {ONE_LINE} Every session is recorded on your machine, and a round runs only when"
    " you start it."
)
# The page's sections, named in the band's menu.
SECTIONS = (("The idea", "idea"), ("Get started", "start"), ("Rounds", "rounds"))
# Each legal page: its source in legal/ (and its plain-words summary, NAME-plain.md), its description.
LEGAL = {
    "privacy": "What reaches nock's makers from nock.dev and from nock: the usage report, shared summaries, reports you write, and your rights.",
    "terms": "The terms of nock.dev and api.nock.dev; the software itself is MIT licensed.",
}
# The visitor's choice of the legal pages' summary, kept in their browser only once they turn it off.
TLDR_KEY = "nock.legal.tldr"

ICONS = {
    "github": '<svg viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M8 0a8 8 0 0 0-2.53 15.59c.4.07.55-.17.55-.38v-1.33c-2.23.48-2.7-1.07-2.7-1.07-.36-.92-.89-1.17-.89-1.17-.73-.5.06-.49.06-.49.8.06 1.23.83 1.23.83.71 1.23 1.87.87 2.33.67.07-.52.28-.87.5-1.07-1.78-.2-3.65-.89-3.65-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82a7.6 7.6 0 0 1 4 0c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.28.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48v2.2c0 .21.15.46.55.38A8 8 0 0 0 8 0z"/></svg>',
}


def slug(text: str) -> str:
    """GitHub's anchor for a heading, so the guides' own links land."""
    text = re.sub(r"<[^>]+>|`|['’]", "", text).lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def inline(text: str) -> str:
    """Code, bold, italics and links, the rest escaped. Code spans are set aside
    first, so emphasis and links can wrap them and never reach inside them."""
    spans: list[str] = []

    def aside(match: re.Match[str]) -> str:
        spans.append(f"<code>{html.escape(match.group(1))}</code>")
        return f"\0{len(spans) - 1}\0"

    text = html.escape(re.sub(r"`([^`]+)`", aside, text), quote=False)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", text)

    def link(match: re.Match[str]) -> str:
        target = html.unescape(match.group(2))  # the text around it is escaped already
        if not re.match(r"[a-z]+:|#|/", target):
            target = REPOSITORY + target
        return f'<a href="{html.escape(target)}">{match.group(1)}</a>'

    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, text)
    return re.sub(r"\0(\d+)\0", lambda match: spans[int(match.group(1))], text)


class Converter:
    """The Markdown the legal pages use: headings, paragraphs, nested lists,
    fenced code, tables, block quotes."""

    def __init__(self, text: str) -> None:
        self.lines = text.replace("\r", "").split("\n")
        self.index = 0
        self.headings: list[tuple[int, str, str]] = []

    def convert(self) -> str:
        return self.blocks(0)

    def blocks(self, indent: int) -> str:
        out: list[str] = []
        paragraph: list[str] = []

        def flush() -> None:
            if paragraph:
                out.append(f"<p>{inline(' '.join(paragraph))}</p>")
                paragraph.clear()

        while self.index < len(self.lines):
            raw = self.lines[self.index]
            stripped = raw.strip()
            current = len(raw) - len(raw.lstrip())
            if stripped and current < indent:
                break
            line = raw[indent:] if len(raw) >= indent else raw.lstrip()
            if not stripped:
                flush()
                # A blank line ends a list item's body unless the next line is still indented.
                following = next(
                    (item for item in self.lines[self.index + 1 :] if item.strip()), ""
                )
                if indent and len(following) - len(following.lstrip()) < indent:
                    self.index += 1
                    break
                self.index += 1
                continue
            if line.startswith("```"):
                flush()
                self.index += 1
                code = []
                while self.index < len(self.lines) and not self.lines[
                    self.index
                ].strip().startswith("```"):
                    code.append(self.lines[self.index][indent:])
                    self.index += 1
                self.index += 1
                shown = html.escape("\n".join(code))
                out.append(f"<pre><code>{shown}</code></pre>")
                continue
            heading = re.match(r"(#{1,4})\s+(.*)", line)
            if heading and not indent:
                flush()
                level = len(heading.group(1))
                text = inline(heading.group(2))
                anchor = slug(heading.group(2))
                self.headings.append((level, anchor, text))
                out.append(f'<h{level} id="{anchor}">{text}</h{level}>')
                self.index += 1
                continue
            if line.startswith(">"):
                flush()
                quoted = []
                while self.index < len(self.lines) and self.lines[self.index][indent:].startswith(
                    ">"
                ):
                    quoted.append(self.lines[self.index][indent:].lstrip(">").strip())
                    self.index += 1
                body = Converter("\n".join(quoted)).convert()
                out.append(f"<blockquote>{body}</blockquote>")
                continue
            if line.startswith("|"):
                flush()
                out.append(self.table(indent))
                continue
            marker = re.match(r"([-*]|\d+[.)])\s+", line)
            if marker:
                flush()
                out.append(self.list(indent, marker.group(1)[0].isdigit()))
                continue
            paragraph.append(stripped)
            self.index += 1
        flush()
        return "\n".join(out)

    def list(self, indent: int, ordered: bool) -> str:
        items = []
        while self.index < len(self.lines):
            raw = self.lines[self.index]
            line = raw[indent:]
            marker = re.match(r"([-*]|\d+[.)])\s+", line)
            if not marker or len(raw) - len(raw.lstrip()) != indent:
                break
            body_indent = indent + marker.end()
            self.lines[self.index] = " " * body_indent + line[marker.end() :]
            items.append(f"<li>{self.blocks(body_indent)}</li>")
        tag = "ol" if ordered else "ul"
        return f"<{tag}>{''.join(items)}</{tag}>"

    def table(self, indent: int) -> str:
        rows = []
        while self.index < len(self.lines) and self.lines[self.index][indent:].startswith("|"):
            line = self.lines[self.index].strip().strip("|")
            # `\|` is a pipe inside a cell, as GitHub reads it.
            cells = [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", line)]
            rows.append(cells)
            self.index += 1
        head, body = rows[0], rows[2:]
        out = ['<div class="table"><table><thead><tr>']
        out += [f"<th>{inline(cell)}</th>" for cell in head]
        out.append("</tr></thead><tbody>")
        for row in body:
            out.append("<tr>" + "".join(f"<td>{inline(cell)}</td>" for cell in row) + "</tr>")
        out.append("</tbody></table></div>")
        return "".join(out)


# --- the frame and the page -----------------------------------------------------------------------


def menu() -> str:
    """The band's menu: the page's sections, then GitHub; from a legal page, back to the one page."""
    links = [f'<a href="/#{anchor}">{name}</a>' for name, anchor in SECTIONS]
    icons = f'<a class="icon" href="{GITHUB}" aria-label="nock on GitHub" title="GitHub">{ICONS["github"]}</a>'
    return "\n".join(links) + f'\n<span class="icons">{icons}</span>'


def framed(url: str, title: str, description: str, menu: str, main: str, head: str = "") -> str:
    """A page in the site's frame, served at `url`: the band with `menu`, the main column, the footer,
    whose line about Logika is tagged with the page it is on."""
    page = url.strip("/") or "home"
    return (
        LAYOUT.read_text(encoding="utf-8")
        .replace("{{ logika:footer }}", html.escape(logika(f"{page}-footer")))
        .replace("{{ title }}", html.escape(title))
        .replace("{{ description }}", html.escape(description))
        .replace("{{ seo }}", seo_head(url) + "\n" + social_head(url, title, description))
        .replace("{{ head }}", head)
        .replace("{{ menu }}", menu)
        .replace("{{ main }}", main)
        .replace("{{ github }}", GITHUB)
    )


def layout(url: str, title: str, description: str, main: str, head: str = "") -> str:
    return framed(url, title, description, menu(), main, head)


# The site while it is closed (`web/deploy.py HOST --coming-soon`): its home page, in the site's frame with
# no menu, since the page it would name is not released.
COMING_SOON = ("nock — coming soon", f"{TAGLINE} Coming soon.")


def coming_soon() -> str:
    """The closed site's home page: the name, the tagline and Coming soon, the legal pages in its footer."""
    title, description = COMING_SOON
    main = (
        '<div class="frame story story-b">\n'
        '<section class="card intro wide-intro" aria-labelledby="coming-soon-title">\n'
        '  <span class="label">nock</span>\n'
        '  <h1 id="coming-soon-title">Coming soon</h1>\n'
        f"  <p>{html.escape(TAGLINE)}</p>\n"
        "</section>\n"
        "</div>"
    )
    return framed("/", title, description, "", main)


def home_page() -> str:
    """The one page's main: home.html with the addresses filled in."""
    filled = LOGIKA_PLACE.sub(
        lambda match: html.escape(logika(match.group(1))),
        HOME.read_text(encoding="utf-8").replace("{{ github }}", GITHUB),
    )
    if "{{" in filled:
        raise SystemExit("web/home.html names a placeholder build.py does not fill")
    return filled


HOME_HEAD = '<script src="/tabs.js" defer></script>\n<script src="/tldr.js" defer></script>'


def legal_page(name: str) -> tuple[str, str]:
    """The page's title, and its main: the title with the switch at the right end of its line, the
    summary alone while the switch is on (the default), the full text alone while it is off; without
    script, both."""
    text = (HERE / "legal" / f"{name}.md").read_text(encoding="utf-8")
    title = re.match(r"# (.+)\n", text)
    assert title, f"legal/{name}.md starts with its title"
    body = Converter(text).convert()
    heading, rest = body.split("\n", 1)
    summary = Converter((HERE / "legal" / f"{name}-plain.md").read_text(encoding="utf-8")).convert()
    main = f"""<div class="frame legal">
<article class="card article">
<div class="legal-head">
{heading}
<div class="tldr-control" hidden><button type="button" class="switch" role="switch" id="tldr" aria-checked="true"><span></span></button><label for="tldr">TL;DR</label></div>
</div>
<section class="plain" aria-label="TL;DR">
{summary}
<p class="note">In short. The full text is the one that applies: turn TL;DR off to read it.</p>
</section>
<section class="full" aria-label="{html.escape(title.group(1))}">
{rest}
</section>
</article>
</div>
<script>
// The summary is on unless the visitor turned it off; only turning it off is kept, in their browser.
const control = document.querySelector(".tldr-control");
const toggle = document.getElementById("tldr");
const root = document.documentElement;
root.dataset.tldr = root.dataset.tldr === "off" ? "off" : "on";
control.hidden = false;
toggle.setAttribute("aria-checked", String(root.dataset.tldr === "on"));
toggle.addEventListener("click", () => {{
  const on = root.dataset.tldr !== "on";
  root.dataset.tldr = on ? "on" : "off";
  toggle.setAttribute("aria-checked", String(on));
  try {{
    if (on) localStorage.removeItem({json.dumps(TLDR_KEY)});
    else localStorage.setItem({json.dumps(TLDR_KEY)}, "off");
  }} catch {{}}
}});
</script>"""
    return title.group(1), main


# --- what crawlers and LLMs read: canonicals, JSON-LD, the sitemap, robots.txt, llms.txt --------

ORIGIN = "https://nock.dev"
COMPANY = "Parallel Labs, S.L."
CONTACT = "support@logika.host"
ORGANIZATION = {
    "@context": "https://schema.org",
    "@type": "Organization",
    "@id": f"{ORIGIN}/#organization",
    "name": COMPANY,
    "url": f"{ORIGIN}/",
    "email": CONTACT,
    "vatID": "ESB05585526",
    "sameAs": ["https://github.com/logika-labs", LOGIKA],
}


def software() -> dict[str, object]:
    """nock as an open-source dev tool, free, MIT licensed, on PyPI."""
    return {
        "@context": "https://schema.org",
        "@type": "SoftwareApplication",
        "name": "nock",
        "url": f"{ORIGIN}/",
        "description": TAGLINE,
        "applicationCategory": "DeveloperApplication",
        "operatingSystem": "macOS, Linux",
        "license": "https://opensource.org/licenses/MIT",
        "isAccessibleForFree": True,
        "downloadUrl": "https://pypi.org/project/nock/",
        "installUrl": f"{ORIGIN}/#start",
        "sameAs": GITHUB,
        "author": {"@id": ORGANIZATION["@id"]},
        "publisher": {"@id": ORGANIZATION["@id"]},
        "offers": {"@type": "Offer", "price": 0, "priceCurrency": "USD"},
    }


def structured_data(url: str) -> list[dict[str, object]]:
    """The JSON-LD a page carries: the maker on every page, and nock itself on the landing page."""
    return [ORGANIZATION, software()] if url == "/" else [ORGANIZATION]


def seo_head(url: str) -> str:
    """The page's canonical link and its JSON-LD, `<` escaped so no string closes the script."""
    scripts = [
        '<script type="application/ld+json">'
        + json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
        + "</script>"
        for data in structured_data(url)
    ]
    return "\n".join([f'<link rel="canonical" href="{ORIGIN}{url}">', *scripts])


# The preview a link to any page shows: the owner's art, cropped to 1200x630 from its 16:9 original
# around the large creature at the bottom left and the one at the top right.
OG_IMAGE = "/og.jpg"
OG_IMAGE_SIZE = (1200, 630)
OG_IMAGE_ALT = (
    "nock's pixel creatures, chunky black blocks with foil eyes, floating over an iridescent foil "
    "field on black halftone."
)


def social_head(url: str, title: str, description: str) -> str:
    """The OpenGraph and Twitter tags a shared link is previewed from: the page's own title,
    description and canonical address, and the site's image."""
    width, height = OG_IMAGE_SIZE
    tags = [
        ("property", "og:type", "website"),
        ("property", "og:site_name", "nock"),
        ("property", "og:title", title),
        ("name", "twitter:title", title),
        ("property", "og:description", description),
        ("property", "og:url", f"{ORIGIN}{url}"),
        ("property", "og:image", f"{ORIGIN}{OG_IMAGE}"),
        ("property", "og:image:width", str(width)),
        ("property", "og:image:height", str(height)),
        ("property", "og:image:alt", OG_IMAGE_ALT),
        ("name", "twitter:card", "summary_large_image"),
        ("name", "twitter:image:alt", OG_IMAGE_ALT),
    ]
    return "\n".join(
        f'<meta {kind}="{name}" content="{html.escape(value)}">' for kind, name, value in tags
    )


def last_changed(sources: list[Path], today: str) -> str:
    """The day the sources last changed in git, or `today` for sources not yet committed."""
    found = subprocess.run(
        ["git", "log", "-1", "--format=%cs", "--", *(str(path) for path in sources)],
        cwd=HERE,
        capture_output=True,
        text=True,
    )
    return found.stdout.strip() or today


def sitemap(lastmod: dict[str, str]) -> str:
    urls = "".join(
        f"  <url>\n    <loc>{ORIGIN}{url}</loc>\n    <lastmod>{day}</lastmod>\n  </url>\n"
        for url, day in lastmod.items()
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}</urlset>\n"
    )


def robots() -> str:
    return f"User-agent: *\nAllow: /\n\nSitemap: {ORIGIN}/sitemap.xml\n"


def llms() -> str:
    """llmstxt.org: an H1, a blockquote summary, then sections of links with a line each."""
    sections = [
        ("Start", [f"- [What nock is]({ORIGIN}/): {SUMMARY}"]),
        (
            "Legal",
            [f"- [{legal_title(name)}]({ORIGIN}/{name}/): {line}" for name, line in LEGAL.items()],
        ),
        (
            "Optional",
            [
                f"- [Source]({GITHUB}): nock's repository on GitHub, MIT licensed.",
                f"- [Docs]({GITHUB}/tree/main/src/nock/docs): nock's documentation, the terms agents read with `nock docs` and the guides.",
            ],
        ),
    ]
    lines = [
        "# nock",
        "",
        f"> {SUMMARY}",
        "",
        f"nock is open source under the MIT License, standard-library Python with no dependencies, "
        f"vendored into the repository that uses it: `uvx nock init`. Made by {COMPANY} for coding agents; "
        f"contact {CONTACT}.",
        "",
    ]
    for heading, links in sections:
        lines += [f"## {heading}", "", *links, ""]
    return "\n".join(lines)


def legal_title(name: str) -> str:
    return (
        (HERE / "legal" / f"{name}.md")
        .read_text(encoding="utf-8")
        .splitlines()[0]
        .removeprefix("# ")
    )


def build(site: Path, today: str | None = None) -> list[Path]:
    """Write every page under `site`, and what crawlers read beside them; the files written. A
    page's sitemap date is the day its sources last changed in git, `today` (the build's day by
    default) for sources not yet committed."""
    today = today or date.today().isoformat()
    title, description = HOME_PAGE
    written = {"index.html": layout("/", title, description, home_page(), HOME_HEAD)}
    sources = {"/": [HOME, LAYOUT]}
    for name, line in LEGAL.items():
        heading, main = legal_page(name)
        head = (
            f'<script>try {{ if (localStorage.getItem({json.dumps(TLDR_KEY)}) === "off") '
            'document.documentElement.dataset.tldr = "off"; } catch {}</script>'
        )
        written[f"{name}/index.html"] = layout(f"/{name}/", f"{heading} · nock", line, main, head)
        sources[f"/{name}/"] = [HERE / "legal" / f"{name}.md", HERE / "legal" / f"{name}-plain.md"]
    written["robots.txt"] = robots()
    written["sitemap.xml"] = sitemap(
        {url: last_changed(paths, today) for url, paths in sources.items()}
    )
    written["llms.txt"] = llms()
    paths = []
    for relative, text in written.items():
        path = site / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        paths.append(path)
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--site", type=Path, default=SITE, help="where to write the pages")
    arguments = parser.parse_args()
    for path in build(arguments.site):
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
