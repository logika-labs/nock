# nock.dev

The website, kept beside the code it documents. It is not part of nock: `nock
init` vendors `src/nock/` only, and the package is built from `src/` only.
Standard library only, like nock.

```
layout.html        every page's frame: the band and its menu, the main column, the footer
home.html          the one page: the idea and getting started (each short under a TL;DR switch),
                   reflection as three example rounds, and what nock was built for
legal/             privacy.md and terms.md, each with its plain-words summary (NAME-plain.md)
site/              style.css, tabs.js (the example rounds' tabs, under Reflection), tldr.js (the TL;DR switches of the idea and Get started), fonts/, the icons (favicon.svg,
                   favicon-32.png, favicon-16.png, favicon.ico, apple-touch-icon.png), fishing.webp (the art
                   of Logika's section), og.jpg (the
                   link preview, the owner's art cropped to 1200x630); the pages, robots.txt,
                   sitemap.xml and llms.txt are built into it (gitignored)
build.py           the pages: home.html and legal/, each set in layout.html; and what crawlers
                   read: each page's canonical link and JSON-LD, robots.txt, sitemap.xml (each
                   page dated by its sources' last commit) and llms.txt
deploy.py          build, and release to Logika's box (/srv/sites/nock.dev), with nock.dev.caddy,
                   Caddy's site for it there
```

The column, the type scale and the look are nock's own, in `site/style.css`. The site is light only.

## Build

```sh
python3 web/build.py
python3 -m http.server -d web/site   # then open http://localhost:8000
```

**The page** says what nock is, how to start, and what each reflection round does. Every command it
shows is one `nock --help` lists (or the example tool it defines itself), every round one in `src/nock/rounds/`, and every skill one
`nock init` installs (`tests/test_web.py` holds it to that), so change the page with the CLI. nock's
documentation is nock's own, `src/nock/docs/`, read with `nock docs`; the page links to the
repository for it rather than repeating it.

**Links to Logika** carry `utm_source=nock.dev&utm_medium=referral&utm_content=PLACE`, the place on the
page they are (`{{ logika:PLACE }}` in `home.html`; written out in the legal pages' text), so Logika's sign-up
counts nock.dev's referrals; `tests/test_web.py` holds every one to it. The JSON-LD names Logika bare.

**Reflection** says what a round is, then shows three from start to finish, a tab each (`data-tabs-for`,
`site/tabs.js`; the address can name one, `/#audit`; without script, all show): a toolbox round, which
builds, and an audit and a fuzz round, which only report. Each is the same four steps (due, work, report, after),
the words beside what you would see: a Claude Code session, or the round's report (`.report`). The due
line is the one `nock.status` says (`tests/test_web.py` holds it to that), every panel is marked
"Example", and the numbers in them are examples; the thresholds in the text are each round's
`round.toml`.

**nock was built for Logika** follows: its art on the left (`site/fishing.webp`, a creature ice-fishing for a
ladybug, cropped to the scene on a transparent ground; two fifths of the card, first when stacked on a phone), and beside it what Logika is, that nock is the toolbox its team built, and a black "Check it out"
button to it at their bottom right, level with the art's bottom (after the words when stacked).

**The close** repeats the hero's install line and buttons. "tell us" in its title opens a floater
asking for a note from a session: an HTML popover, no script, opened under the word where the browser
anchors it and low on the screen elsewhere; its ×, Escape or a click outside closes it. The facts (license,
runtime, agents) are the line under the title.

**The icons** are a black lowercase n with nock's pink (#ff9ad5) offset up-left and cyan (#8fe9ff)
down-right, no tile: `favicon.svg` is the drawing. The PNGs are rendered from it in Chromium (an `<img>` at the size,
screenshotted with a transparent background): `favicon-32.png` as drawn; `favicon-16.png` from the
same n redrawn on a 16-pixel grid (stems and arch on whole pixels, the colours 1 pixel off), since
the drawing's half-pixel edges blur at 16; `apple-touch-icon.png` (180) with the n at 80% on a white
square of radius 7/32, since iOS puts a transparent icon on black; and
`magick favicon-16.png favicon-32.png favicon.ico`.

The legal pages carry the TL;DR switch at the right end of the title's line. They show only their
summary while it is on (the default) and only the full text while it is off; without script, both. Turning it off is kept in the visitor's
browser's `localStorage`, as the privacy policy says.

## Release to the box

```sh
python3 web/deploy.py ops@195.154.239.121    # build from the committed tree, show the steps, ask, release
python3 web/deploy.py ops@195.154.239.121 --rollback  # switch back to the release before the current one
```

nock.dev is served from Logika's box, beside api.nock.dev (`deploy/runbooks/sites.md` in Logika's
repository has its DNS records). A release stages `site/`'s tracked files and the
built pages in `web/build/release/ID` (so pages left by earlier builds never ship), copies them over
SSH to `/srv/sites/nock.dev/releases/ID`, and switches `current`, the link Caddy serves, in one
rename; the five newest releases stay. It installs `nock.dev.caddy` as
`/etc/caddy/sites/nock.dev.caddy` when it changed, which the box's Caddyfile imports, validates it
with that Caddyfile (the previous one goes back if Caddy refuses it) and reloads Caddy, which
issues nock.dev's and www.nock.dev's certificates. Nothing
runs before you answer `y`.

A release or rollback naming box-1 goes to its standby right after (`STANDBY`, the spare that takes over a
dead box-1: `deploy/runbooks/restore.md` §7 in Logika's repository), so nock.dev's files are there when a
takeover repoints its records. While the standby stands by (its Postgres following box-1's), `nock.dev.caddy`
waits as `/srv/sites/nock.dev/nock.dev.caddy`, out of Caddy's reach, and the takeover installs it.

## The API

api.nock.dev, where `nock share` sends a summary, nock its usage reports and
`nock report` what someone wrote,
is not part of the site: it is `server/` at the repository's root, a
distribution of its own (FastAPI on Postgres, on Logika's box). Its
`README.md` has the endpoints, the rate limit, the deploy and the
provisioning. `nock share` posts to `https://api.nock.dev/reflections` (the
`endpoints.reflections` setting), the usage reports go to
`https://api.nock.dev/usage` (`endpoints.usage`), and `nock report` to
`https://api.nock.dev/reports` (`endpoints.reports`).
