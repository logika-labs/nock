---
term: tools.python
aliases: [python-version, older-python, annotated]
description: A tool on Python 3.8 or 3.9: postponed annotations, and Annotated from nock.compat
---

nock runs on Python 3.8 and newer, and so do the tools when the project's Python is old. Start a tools module with `from __future__ import annotations`: nock reads the hints itself there, so `list[str]`, `str | None` and `NotRequired[...]` work on any of them. Python 3.8's `typing` has no `Annotated`; `from nock.compat import Annotated` is `typing`'s wherever it has one. `nock.compat` also has `tomllib` and `StrEnum` for 3.10 and older.
