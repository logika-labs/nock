---
term: guide.logika
aliases: []
description: In a Logika project, the round that writes the rules which catch bugs before they happen
---

# nock in Logika

nock grew up inside [Logika](https://logika.host), and in a Logika project it
has one more round: the one that catches bugs before they happen, and says
what is worth measuring.

## Tests pass, and the bug ships anyway

Logika is observability and analytics for coding agents. A project declares a
typed ledger, `logika.json`, of the events its code emits as OpenTelemetry
spans: what each event means and the params it carries. Logika's server
judges the stream of events against the ledger's rules, and when the system
misbehaves, it raises an anomaly into a queue your own coding agent works
through: it wakes up, claims the anomaly, reads the evidence and fixes it.

That works only as well as the rules. `logika map` shows where they are
missing: a param **unread**, one no rule of its event reads (a validate
copied onto several events reads none of their params); an event of **verdicts**,
logged where the code decides but carrying only what it decided, not what
it decided on; a function deciding on a lookup (**decisions**) that logs
what it found but not what it looked for; a function **silent**, doing
something that matters and logging nothing; a function marked immaterial
whose covering event is itself open (**uncovered**). A value no rule reads never fires. And
writing rules is exactly the kind of work that gets skipped: it isn't a
feature, nothing fails without it, and its value shows only on the day it
catches something. So nock makes it a round.


## The logika round

In a project with a `logika.json` at its root and the `logika` CLI on PATH,
nock has one more round, `logika`, with two subrounds, and `nock init`
installs a skill for each: `/logika-instrument` and `/logika-analytics`.
`/logika-instrument` is how a Logika project is instrumented, the first time
as much as again: it sets the project up where it isn't yet (the components
in `logika.json`, the enhancer where each process starts) before its run.

- **`logika.instrument`** splits the code into areas, a subagent each. Each
  logs what its area does and writes its rules in one pass: for each
  decision and write, the values it read and the state it wrote, before and
  after, and the rule that compares them (the state written is the one
  requested, the actor may do it, a count moves by exactly the change); for each param no rule reads, a rule of its event's own comparing it;
  validations, paths, timeouts, invariants, error marking, each rule with a
  one-sentence description that becomes the anomaly's title when it fires.
  It works until `logika map` leaves each item in its area logged, marked
  immaterial with its reason in `config.immaterial` (and, for code that
  decides, the event covering it, seen in a run and itself closed), or left open with a
  one-line reason in its report. After the first run it looks only at what
  changed since the last: the commit that ends a run carries the trailer
  `Logika-Instrument: <run>`, and the next run diffs from the latest such
  commit to HEAD and takes up only the map's items in the functions and
  lines that diff touched, and the events whose declaration or rules
  changed. The trailer is all it keeps between runs. It is due once the
  map's open items grew by 5 since its last run;
- **`logika.analytics`** declares what you want to measure: which params are identities
  and dimensions, the funnels, milestones and views, so that Logika's analytics
  fill from real captures. It is due once 5 events were added to the ledger.

They are never automatic: they run only when you ask. When one is due, the
session start says so, in its one line; `nock status` always says.

## How a run goes

1. **`nock reflect logika.instrument`**, once the project is set up, in its
   brief (`nock docs logika.instrument`), starts a run and writes its
   material: the repository's `logika map` when it starts, and its open
   items in what this run looks at: everything on the first run, what
   changed since the last on a later one.
2. **The lead lists the entry layers and splits the code**: every way work
   enters each component (each router or API, each queue's consumers, the
   webhooks, the scheduled jobs, the commands), read from the code, then
   areas, a component's directory or part of a large one, so that each
   layer is in one or named in the report as left out with its reason, and
   dispatches one part per area, all at once. The default is everything:
   `logika map` lists every function that logs nothing, and each is logged
   or marked immaterial, with its reason, in `logika.json`'s
   `config.immaterial` (a whole directory or file at once where nothing in
   it matters), which the next map reads. Each part
   reads the code, the product's docs and copy and real captures (`logika
   query sql`), learns what to log and the forms from Logika's own docs
   (`logika docs instrument`, `logika docs rules`) rather than a copy, and
   changes its area's code and its own entries in `logika.json`. Thresholds
   come from the data, with a stated margin.
3. **A real run verifies it**: each part, then the lead over the whole,
   runs the tests, or the project's demo when it has one, under `logika
   test`, and revisits each event never seen on a path the run took, each
   error answered with no span failed, and each map item the run went
   through. Then the noise check: `logika replay '{"on": "capture"}'`, or
   a query over production's events, judges the new rules against normal
   behavior, before anything is submitted. What fires on it is fixed or
   dropped; the rest is kept, since a little noise is calibrated in production, and a
   missing rule never fires.
4. **A rule that needs state the code doesn't record gets it.** The part
   adds the field to the code and the ledger, rather than writing a weaker
   rule.
5. **It works on its own.** What is in doubt, the lead and its parts decide,
   taking the answer they recommend, and the run's report lists every such
   call, with its alternative, for you to review afterwards.
6. **`nock reflect --submit JSON`**, once per run, requires its report and
   a `logika.json` that parses, records the rules and declarations changed,
   each with what showed it, the ledger's numbers and the map's open items
   before and after, and commits the record and `logika.json`, the commit
   ending in its `Logika-Instrument:` trailer.
   Deploying the ledger (`logika sync`) is left to your word.

The analytics subround goes the same way, with one part for the whole and
the lead alone writing `logika.json`.

## Why it is a round

The same idea as the toolbox round, applied to a different kind of tool. A rule
in a ledger is code, not prose: it fires or it doesn't, and the next run can
see which. A run reads what the code does and what production actually
sends, writes down what must hold, and checks it against real traffic before
anything breaks. When a bug does ship, the rule is already there, and your agent
is woken to fix it.

Each subround keeps its own runs, so none moves another's window.
