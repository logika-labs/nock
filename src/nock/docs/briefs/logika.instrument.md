---
term: logika.instrument
aliases: []
description: "Instrumenting a Logika project: set it up, split the code into areas, an agent each, then report"
---

# The logika.instrument subround

This is how a Logika project is instrumented, the first time or again: you
lead it. The parts instrument the code and write its rules, an area each;
you set the project up, split the code, check their work as a whole, report
and submit. Whatever this session was doing waits. The run works on its own:
what is in doubt, you and the parts decide, taking the answer you recommend,
and your report lists every such call for the owner to review.

**Set up first**, each step only where it is not done yet:

1. **Describe the components.** What runs in production goes in
   `logika.json`'s `components` (`logika docs ledger`).
2. **Set the enhancer up** where each process starts (`logika docs
   instrument.<language>`). `logika check` passes.

Then start the run with `.nock/nock reflect logika.instrument`, or pick up
the one under way: it prints the run's material, its agents with their
briefs, the files to write and the submit.

3. **What is owed first.** The last run's rules that fired on normal
   behaviour (`logika query` shows them): fix them or take them out.
4. **List the entry layers, then split.** The material is `logika map` when
   the run started, and what this run looks at. The first run, with no
   commit carrying a `Logika-Instrument:` trailer, looks at the whole
   repository, by its directories. A later one looks only at what changed
   since the latest such commit: its open items are those in the functions
   and lines that diff touched and the events whose declaration or rules
   changed in `logika.json`; the rest were looked at before. Before
   splitting, list each component's entry layers from the code (`logika docs
   instrument.layers`): every way work enters it, found where it is
   registered, never guessed from directory names: each HTTP router or route
   group and each API and API version, RPC and GraphQL services, each
   queue's consumers, the webhooks received, cron and scheduled jobs, the
   CLI and admin commands. Then split the code into areas, each a
   component's directory or a part of a large one, on a later run only the
   areas holding what changed, so that every layer is in an area; a layer no
   area takes is on your list as left out, with its reason. However the run
   is bounded (a budget, a deadline, a number of parts), a layer is never
   left out unsaid, and one the product's promises rest on (an API others
   build on, a webhook that moves money) is never the one left out. The
   default is everything: the map lists every function that logs nothing,
   and the parts close each item in scope by logging it or by marking it
   immaterial in `config.immaterial` with its reason (a whole directory or
   file at once where nothing in it matters). They instrument every unit of
   work in their area that is in scope, not only the listed items: the map
   is a meter, not the plan.
5. **Dispatch** one `logika-instrument` subagent per area, all in one
   message, in the background. Tell each its area, which it owns with
   everything beneath it, the entry layers in it from your list, and on a
   later run what in it changed; that every item is logged or immaterial;
   the material's path; that in `logika.json` it adds and changes only its
   own entries, reading the file again right before each edit; that the
   params are shared by every area, so it reads the ledger's `params` before
   naming one, reuses one that means the same, and names a new one by what
   it is about (`oauth2_token_type`, not `token_type`); that it decides what
   is in doubt, taking the answer it recommends, and lists each call; and
   the command running its area's tests, with the project's demo when there
   is one, for its own real run. If a part fails, say so in the report
   rather than doing its area yourself.
6. **As a whole.** Write the rules the parts brought back that relate one
   area's events to another's. Reconcile the params: one name, one meaning,
   across the areas (two parts naming different things alike, or one thing
   differently). Read the `config.immaterial` entries the parts added: one
   that hides what matters (a handler, a write, a whole layer) is taken
   out and its items go back. `logika check` passes. `logika map` again:
   an area that left items in scope open without a reason in its report
   goes back to its part, or to a new one, once. Then hold your list of
   entry layers to the map: each layer's directories show nothing open but
   what a part brought back with a reason, or the layer is on your list as
   left out; one a part missed goes back to it, or to a new one, once.
7. **Verify with a real run, over the whole.** Run the project's demo if it
   has one (a script, a `make` target, a compose file, a seed: what drives
   the product as its users do; never one that sends or charges anything
   real), else its tests and what traffic you can run, under `logika test
   "<command>"` (`logika docs test`). Revisit what it shows: each event
   `never seen` on a path the run took; each trace `answered an error with
   no span failed` (a refusal of the client's own input keeps its reason;
   any other is failed); each `logika map` item in the code the run went
   through. Send each to the part whose area holds it (or to a new one),
   once, with what the run showed; then run it again. Then the noise check
   (`logika docs replay`): `logika replay '{"on": "capture"}'` on that
   capture, and on one of the tests. Settle what it fires on as `logika
   docs fix.issues` says (Real Bug Or Noise): what fires on normal
   behaviour is fixed; where the docs or copy state the promise it breaks,
   the rule stands and what it fires on is a known issue.
8. **Write `report.md`** for the owner: the map's three counts, from the
   first line of `logika map` before and after (covered: the events and what
   logs; immaterial; left open); the entry layers, each with the part that
   took it or, left out, its reason and what it would take; what is
   immaterial, each `config.immaterial` entry with its reason; the items
   left open, each with its one-line reason; the rules added, each with the
   event it reads; the events and params added; every judgment call you and
   the parts made on what was in doubt, each with the answer taken and the
   alternative, for the owner to review; the run you verified with and what
   it showed; what the noise check fired on and what you did; the known
   issues.
9. **Submit** once, from what the parts reported: a change per rule and
   per event instrumented, each with its `kind`, `target` (the event or
   rule), `why` (what in the code or the docs called for it) and `expect`
   (what it fires on, or what now shows). Kinds: validate, path, timeout,
   rule, invariant, error, instrumentation, other; `tested`, what showed a
   change, is optional. It requires the ledger to parse and commits it with
   the record, the commit ending in the trailer `Logika-Instrument: <run>`,
   which the next run starts from. Before it, mark each component the parts
   covered `instrumented`, and commit the code they changed, saying what it
   now logs, so the trailer's commit comes after it.
10. **Report** the subround in your final message: what is now covered, what
   was marked immaterial, what was left open and why (each entry layer left
   out first), the judgment calls made, and where `report.md` is. Then what
   is the owner's to do: review those calls; merge the branch holding the
   instrumentation into the default branch (name both) unless it is already
   there, since Logika Monitor starts the agents it wakes from the default
   branch, and until then they work without the events and rules; and run
   `logika sync`, after which production is judged by the new rules.
