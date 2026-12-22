# nock

A toolbox your coding agents build for themselves.

nock records what your agents do and turns it into custom tools and checks that
streamline their work.

Agents repeat themselves: the same five shell commands to find out why a test
fails, the same throwaway script, the mistake you have already corrected
twice. The usual fix is prose, and prose goes stale without anyone noticing.
nock's fix is code: a command that no longer fits the project breaks, and the
failure is recorded.

> **A check beats a hook beats prose.**

```sh
uvx nock init
```

Run it inside the repository you want it in, and commit the result. From then
on:

- **every call and session is recorded** on your machine, in a SQLite file
  that is never committed;
- **nock keeps a small memory** of what it learned about the project, which
  every agent starts from, and every agent reports its work to whoever
  dispatched it;
- **rounds come due by what the record counts** (sessions, tool runs,
  failures): the toolbox round improves the toolbox (tools for the work that
  keeps costing turns, repairs for the ones that misbehave, the unused ones
  retired), and the audit and fuzz rounds review and probe the code;
- in a [Logika](https://logika.host) project, **the logika round** writes the
  rules that wake your agent when production breaks them.

nock is standard-library Python 3.8 or newer with no dependencies, vendored into the
project, so it is the project's own code. It shares nothing without your yes.

## Docs

The documentation is in nock itself, `src/nock/docs/`: nock from first
principles, in a few long essays, best read in order (`.nock/nock docs guide`
lists them), and the terms, the short articles agents read (`.nock/nock docs`).

1. [Why nock](src/nock/docs/guides/guide.why.md)
2. [Agents that build their own tools](src/nock/docs/guides/guide.reflection.md)
3. [A CLI agents can use](src/nock/docs/guides/guide.cli.md)
4. [nock in Logika](src/nock/docs/guides/guide.logika.md)
5. [Setting up](src/nock/docs/guides/guide.setup.md)

And the [reference](src/nock/docs/guides/guide.commands.md): every command and
exit code.

## Developing nock

```sh
uv sync
uv run pytest -n 4        # real repositories and processes, no mocks
uv run ruff check && uv run ruff format && uv run basedpyright
```

[ARCH.md](ARCH.md) has how the code is laid out, and `.nock/nock docs
guide.cli` (or [the essay](src/nock/docs/guides/guide.cli.md#nock-is-its-own-first-user))
the gate and how a release goes. `web/` is nock.dev, one page (`web/README.md`).

## Thanks

A special thank you to [David Eyk](https://worldsenoughstudios.com/), for graciously ceding his PyPI project under a similar name!
