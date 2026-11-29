"""Release nock.dev to Logika's box: `python3 web/deploy.py HOST`, from a clean checkout.

There is no default host: the box is always named (an SSH destination with sudo, e.g. ops@box-1). The site
is built from the committed tree into `web/build/release/ID` (the tracked files of `site/`, then the pages, then
the videos the pages play: rendered by `web/videos` into `site/videos/` and not committed, so a release refuses to
go without them), packed, copied over SSH and unpacked as `/srv/sites/nock.dev/releases/ID`; `current`, the link Caddy serves
through, is switched to it in one rename, and the five newest releases are kept. Caddy's site for nock.dev
(`nock.dev.caddy`) is installed as `/etc/caddy/sites/nock.dev.caddy` when it changed, validated with the
box's Caddyfile (the previous one back if Caddy refuses it), and Caddy reloaded. `--rollback` switches
`current` back to the release before it. `--coming-soon` releases the closed site: the coming-soon page as the
home page, beside the legal pages and what they load, so opening the site later is one release without it. The steps are printed first, and nothing runs before the answer
is yes. Standard library only.

Box-1's standby (`STANDBY`, the spare that takes over a dead box-1: Logika's deploy/runbooks/restore.md §7) gets every
release and rollback naming another box too, right after it, from the same build (`boxes`), so nock.dev's files are
there when a takeover repoints its records. While it stands by (its Postgres following box-1's, `standby.signal`),
Caddy's site waits as `/srv/sites/nock.dev/nock.dev.caddy` instead, since Caddy would ask ACME for nock.dev while its
record points at box-1; the takeover installs it.

    python3 web/deploy.py HOST [--coming-soon | --rollback]
"""

from __future__ import annotations

import argparse
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from build import build, coming_soon

HERE = Path(__file__).resolve().parent
DOMAIN = "nock.dev"
SITES = "/srv/sites"
CADDY_SITES = "/etc/caddy/sites"
STANDBY = "ops@62.210.212.206"
STANDBY_SIGNAL = "/var/lib/postgresql/17/main/standby.signal"
CADDY_SITE = HERE / "nock.dev.caddy"
KEEP = 5
VIDEOS = HERE / "site" / "videos"
# A video a page plays: its sources, the renders; its poster and captions are committed.
PLAYED = re.compile(r'<source src="/videos/([^"/]+)"')
# What the closed site keeps: its page, the legal pages and the files they load.
ICONS = ("favicon.svg", "favicon-32.png", "favicon-16.png", "favicon.ico", "apple-touch-icon.png")
OPEN_WHILE_CLOSED = ("index.html", "style.css", "fonts", "og.jpg", *ICONS, "privacy", "terms")


def problems(site: Path) -> list[str]:
    """Why `site` must not be released."""
    return [
        f"{relative} is missing"
        for relative in ("index.html", "style.css", "getting-started/index.html", "docs/index.html")
        if not (site / relative).is_file()
    ]


@dataclass(frozen=True)
class Step:
    what: str
    command: list[str]


def stage(directory: Path) -> None:
    """The site as the committed tree builds it, in `directory`: the tracked files of `site/` (its sheets,
    scripts, fonts and images), then every page. Pages left in `site/` by earlier builds never ship."""
    tracked = subprocess.run(
        ["git", "ls-files", "-z", "--", "site"],
        cwd=HERE,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    for relative in filter(None, tracked.split("\0")):
        target = directory / Path(relative).relative_to("site")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(HERE / relative, target)
    build(directory)


def add_videos(directory: Path, videos: Path = VIDEOS) -> list[str]:
    """Copy into the staged site every render its pages play, from `videos` (where `web/videos` makes them),
    and return the ones missing there."""
    played = sorted(
        {
            name
            for page in directory.rglob("*.html")
            for name in PLAYED.findall(page.read_text(encoding="utf-8"))
        }
    )
    missing = []
    for name in played:
        if not (videos / name).is_file():
            missing.append(name)
            continue
        (directory / "videos").mkdir(exist_ok=True)
        shutil.copyfile(videos / name, directory / "videos" / name)
    return missing


def close(directory: Path) -> None:
    """Turn the staged site into the closed one, in place: the coming-soon page at `/`, the legal pages kept,
    everything else (the other pages, the crawler files listing them) removed."""
    for entry in directory.iterdir():
        if entry.name in OPEN_WHILE_CLOSED:
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()
    (directory / "index.html").write_text(coming_soon(), encoding="utf-8")


def boxes(host: str) -> list[str]:
    """The boxes a release or rollback naming `host` changes, in order: `host`, then the standby unless `host` is it."""
    return [host] if host == STANDBY else [host, STANDBY]


def plan(hosts: list[str], release: str, build_directory: Path) -> list[Step]:
    """Every command of a release to each of `hosts` once it is staged as `build_directory/release`, in order:
    packed once, then copied to and switched on each box."""
    tarball = build_directory / f"{release}.tar.gz"
    remote = f"/tmp/{DOMAIN}-{release}.tar.gz"
    script = activate(SITES, CADDY_SITES, release, remote, CADDY_SITE.read_text(encoding="utf-8"))
    return [
        # macOS tar otherwise adds an AppleDouble `._NAME` beside every file with extended attributes.
        Step(
            "pack the release",
            [
                "env",
                "COPYFILE_DISABLE=1",
                "tar",
                "-C",
                str(build_directory),
                "-czf",
                str(tarball),
                release,
            ],
        ),
        *(
            step
            for host in hosts
            for step in (
                Step(f"copy it to {host}", ["scp", "-q", str(tarball), f"{host}:{remote}"]),
                Step(
                    f"switch {host} to it", ["ssh", host, shlex.join(["sudo", "sh", "-c", script])]
                ),
            )
        ),
    ]


def rollback_plan(hosts: list[str]) -> list[Step]:
    return [
        Step(
            f"switch {host} back", ["ssh", host, shlex.join(["sudo", "sh", "-c", rollback(SITES)])]
        )
        for host in hosts
    ]


# `current` is replaced by rename(2), which is atomic: a request sees the old release or the new one, never
# neither. Perl does it the same way on Debian (perl-base is essential there) and macOS, which has no `mv -T`.
FLIP = """flip() {
\tln -sfn "releases/$1" "$site/current.new"
\tperl -e 'rename($ARGV[0], $ARGV[1]) or die "rename: $!\\n"' "$site/current.new" "$site/current"
\techo "$site/current -> releases/$1"
}
"""


def activate(
    sites: str,
    caddy_sites: str,
    release: str,
    tarball: str,
    caddy_site: str,
    standby_signal: str = STANDBY_SIGNAL,
) -> str:
    """The box's side of a release: Caddy's site for nock.dev installed if it changed (and taken back if
    Caddy refuses it), or on a standby (`standby_signal` exists) kept beside the releases for a takeover,
    `tarball` (holding the directory `release`) unpacked under `sites`, readable by Caddy, `current`
    switched to it, and the KEEP newest releases kept (names sort by age)."""
    site = shlex.quote(f"{sites}/{DOMAIN}")
    caddy = shlex.quote(f"{caddy_sites}/{DOMAIN}.caddy")
    name, packed = shlex.quote(release), shlex.quote(tarball)
    return f"""set -eu
site={site}
caddy={caddy}
{FLIP}mkdir -p "$site/releases" "$(dirname "$caddy")"
cat > "$caddy.new" <<'CADDY'
{caddy_site}CADDY
if [ -e {shlex.quote(standby_signal)} ]; then
\techo "a standby: Caddy's site waits in $site/{DOMAIN}.caddy"
\tmv "$caddy.new" "$site/{DOMAIN}.caddy"
elif cmp -s "$caddy.new" "$caddy"; then
\trm "$caddy.new"
else
\t[ ! -f "$caddy" ] || cp "$caddy" "$caddy.previous"
\tmv "$caddy.new" "$caddy"
\t# Logika's Caddyfile, which imports the site, reads its placeholders from caddy.env.
\tif ! (set -a; [ ! -f /etc/caddy/caddy.env ] || . /etc/caddy/caddy.env
\t\tcaddy validate --config /etc/caddy/Caddyfile --adapter caddyfile); then
\t\tif [ -f "$caddy.previous" ]; then mv "$caddy.previous" "$caddy"; else rm -f "$caddy"; fi
\t\techo "deploy: Caddy refuses the new site; the previous one is back" >&2
\t\texit 1
\tfi
\trm -f "$caddy.previous"
\tsystemctl reload caddy.service
fi
tar -C "$site/releases" --no-same-owner -xzf {packed}
rm -f {packed}
chmod -R a+rX,go-w "$site/releases/"{name}
flip {name}
ls -1 "$site/releases" | sort -r | tail -n +{KEEP + 1} | while read -r old; do
\t[ "$old" = {name} ] || rm -rf "$site/releases/$old"
done
"""


def rollback(sites: str) -> str:
    """The box's side of a rollback: `current` switched to the release before the one it names."""
    site = shlex.quote(f"{sites}/{DOMAIN}")
    return f"""set -eu
site={site}
{FLIP}now=$(readlink "$site/current")
now=${{now#releases/}}
before=$(ls -1 "$site/releases" | sort -r | awk -v now="$now" 'seen {{ print; exit }} $0 == now {{ seen = 1 }}')
if [ -z "$before" ]; then
\techo "no release before $now is kept" >&2
\texit 1
fi
flip "$before"
"""


def release_id(now: datetime, head: str) -> str:
    """Names sort by age: the box keeps the newest five."""
    return f"{now:%Y%m%dT%H%M%SZ}-{head}"


def destination_problem(host: str) -> str | None:
    """Why HOST cannot be the box: empty, or an option ssh would read."""
    if not host.strip() or host.startswith("-"):
        return "name the box as an SSH destination, e.g. ops@box-1"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="deploy.py", description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("host", help="the box, as an SSH destination with sudo")
    parser.add_argument(
        "--rollback", action="store_true", help="switch back to the release before the current one"
    )
    parser.add_argument(
        "--coming-soon",
        action="store_true",
        help="release the closed site: the coming-soon page and the legal pages only",
    )
    arguments = parser.parse_args(argv)
    host: str = arguments.host
    if problem := destination_problem(host):
        print(f"deploy: {problem}", file=sys.stderr)
        return 2
    if arguments.rollback:
        hosts = boxes(host)
        steps, what = (
            rollback_plan(hosts),
            f"Switch {' and '.join(hosts)} back to the release before its current one?",
        )
    else:

        def git(*options: str) -> str:
            return subprocess.run(
                ["git", *options], cwd=HERE.parent, check=True, capture_output=True, text=True
            ).stdout.strip()

        if git("status", "--porcelain"):
            print(
                "deploy: the checkout has uncommitted changes; commit them first", file=sys.stderr
            )
            return 1
        release = release_id(datetime.now(UTC), git("rev-parse", "--short=12", "HEAD"))
        build_directory = HERE / "build" / "release"
        staged = build_directory / release
        stage(staged)
        if found := problems(staged):
            print("deploy: the site is not releasable: " + "; ".join(found), file=sys.stderr)
            return 1
        if arguments.coming_soon:
            close(staged)
            print(
                f"- close it: the coming-soon page at /, only {', '.join(OPEN_WHILE_CLOSED[1:])} beside it"
            )
        elif missing := add_videos(staged):
            print(
                f"deploy: the pages play videos not rendered in {VIDEOS}: {', '.join(missing)};"
                " make them with web/videos (its README, `pnpm finish`)",
                file=sys.stderr,
            )
            return 1
        hosts = boxes(host)
        steps, what = (
            plan(hosts, release, build_directory),
            f"Release {release} to {' and '.join(hosts)}?",
        )
    for step in steps:
        print(f"- {step.what}: {shlex.join(step.command)[:200]}")
    if input(f"{what} [y/N] ").strip().lower() != "y":
        print("deploy: nothing done")
        return 1
    for step in steps:
        print(f"== {step.what}", flush=True)
        if subprocess.run(step.command).returncode != 0:
            print(f"deploy: failed to {step.what}", file=sys.stderr)
            return 1
    print(
        f"switched {' and '.join(hosts)} back"
        if arguments.rollback
        else f"released {release} to https://{DOMAIN}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
