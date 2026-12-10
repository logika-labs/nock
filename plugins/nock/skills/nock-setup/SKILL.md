---
name: nock-setup
description: Set up nock in this repository - vendor nock into .nock/, wire the coding agents' hooks and skills, and commit the result. Use when the user asks to set up, install, add or try nock, a toolbox your coding agents build for themselves.
---

nock is a toolbox coding agents build for themselves: it records every call and session on this machine, keeps a small memory of what it learned about the project, and runs rounds that improve the toolbox, audit the code and fuzz it. It is vendored into the repository as the project's own code. Setting it up takes three steps.

1. **Check where you are.** Run `git rev-parse --show-toplevel` and work at the root it prints. nock needs a git repository: when there is none, ask the user before running `git init`. When `.nock/nock` already exists, nock is set up here: skip to step 3.
2. **Install:** tell the user you are installing nock into this repository, then run the first that is on PATH:
   - `uvx nock@latest init`
   - `pipx run nock init`

   When one fails, tell the user what it printed rather than fetching nock from anywhere else. When neither `uvx` nor `pipx` is found, offer to install uv (https://docs.astral.sh/uv/getting-started/installation/) and run step 2 again once the user agrees. The vendored nock runs on Python 3.12 or newer as `python3` (on Windows, `python`): when `.nock/nock` says its Python is too old or missing, offer to install a newer one, or set `NOCK_PYTHON` to one.

   `init` prints what it found and each file it added or changed. Show the user that list and `git status`, then, once they agree, commit those files (and only those) with a message such as "Set up nock". Do not commit anything else that was already uncommitted.
3. **Next:** run `.nock/nock docs guide.setup` and do what it says for this project, such as making its tests and linters nock's checks, asking the user where it is their call. `.nock/nock docs` lists the rest of nock's docs, which say how it works from here; this skill has nothing to add to them.

An exit code of 42 is the machine's fault (no network, a missing tool): fix it or tell the user, and never change their code for it.
