# nock

![nock](assets/logo.png)

[nock](https://nock.dev) is a toolbox your coding agents build for themselves: an agent-friendly CLI framework, telemetry of every call and session, a small memory of what it learned about the project, and rounds that improve the toolbox, audit the code and fuzz it. It is standard-library Python 3.8 or newer with no dependencies, vendored into the repository as the project's own code.

This plugin sets nock up in the repository you are working in. It has one skill, **nock-setup** (`/nock:nock-setup` in Claude Code, `/nock-setup` in Antigravity), which you can also start by asking your agent to "set up nock in this repository". It has no hooks, MCP servers, rules or commands of its own. The same plugin works in Claude Code, Codex, Cursor and Antigravity: each reads its own manifest (`.claude-plugin/`, `.codex-plugin/`, `.cursor-plugin/`, `.antigravity-plugin/`) and the one skill.

## Install

In Claude Code:

```
/plugin marketplace add logika-labs/nock
/plugin install nock@nock
```

In Codex:

```
codex plugin marketplace add logika-labs/nock
codex plugin add nock@nock
```

In Cursor, add `logika-labs/nock` as a team marketplace, enable nock and ask Cursor to set up nock in this repository.

In Antigravity (`agy`):

```
agy plugin install https://github.com/logika-labs/nock/tree/main/plugins/nock
```

Without a plugin, the same skill installs with `npx skills add logika-labs/nock`.

## What the skill does

1. **Checks the repository:** nock needs git; the skill asks before running `git init`, and stops early when nock is already set up.
2. **Installs nock** with `uvx nock@latest init` (or `pipx run nock init`), which fetches nock from [PyPI](https://pypi.org/project/nock/) and vendors it into `.nock/`, writes a short primer the agents read (imported into `CLAUDE.md`, and in `AGENTS.md` for Codex, Cursor and Antigravity), and wires the hooks and skills of the coding agents it finds (Claude Code, Codex, Cursor, Antigravity). It shows you what changed and commits it once you agree.
3. **Points the agent at nock's own docs**, `.nock/nock docs`, which say the rest.

## What leaves your machine

The plugin itself sends nothing, and neither does nock unless you say yes. `uvx` or `pipx` download nock from PyPI. What nock records about your project stays in your repository, in a SQLite file that is never committed. nock asks once whether to send a weekly usage report (counts and categories only), and sends a reflection round's summary or a report you write only after showing you exactly what would be sent. The [privacy policy](https://nock.dev/privacy/) covers it in full; the [terms](https://nock.dev/terms/) cover nock.dev and its service. nock itself is MIT licensed.

## Support

Open an issue at [github.com/logika-labs/nock](https://github.com/logika-labs/nock/issues), or write to support@logika.host.
