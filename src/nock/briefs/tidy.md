# Tidy up the topics

The owner of this project pressed Tidy up in nock's studio. The topics
(tasks, to the owner) are where agents put their work before the owner: each
a stream of work with a state, a status line and a place in the owner's
order, holding decisions, proposals, assets and a review. Over time it
sprawls. Your job is to leave it in order, so the owner sees what matters
first. They read your words when you finish.

They are files under `.nock/shared/topics/` (`.nock/nock docs files`), and
you change them by writing new event files, any name ending `.json`, in a
topic's `events/`; nothing is ever edited. Everything you write lands as one
commit when you finish, and the owner can undo it with one click; still,
change only what you can justify from what is there. Read first:

    {{ index }}                              # every topic in a line
    .nock/local/views/<topic>.md             # a topic whole
    .nock/nock search "<words>"

# What to do

1. **Set where each topic stands,** from what is actually there:
   `{"kind": "state", "state": "done", "status": "…"}` — planned, active,
   review (its work built, its review composed, only the owner's look
   left), done (finished, nothing open) or abandoned (superseded or stale,
   with a status saying by what).
2. **Prioritize.** Give every planned, active or review topic its place in
   the owner's order, 1 first, by what needs the owner soonest and matters
   most, with a one-line reason in its status: `{"kind": "state",
   "priority": 1, "status": "first: three proposals block the release"}`.
   Done and abandoned topics take no priority (`"priority": 0` takes one
   away).
3. **Describe.** A topic whose description no longer says what it is about
   gets a new one: `{"kind": "described", "description": "…"}`.

Leave verdicts on proposals to the owner, leave alone what the owner is
still discussing (they wrote last in its chat) and anything you are unsure
of. Write only in `.nock/shared/topics/`, and run nothing else. Don't write
messages, items or reviews.

# When you finish

End with a short summary for the owner, as markdown: its first line says in
a few words what you did, then a short list: what you set done or abandoned
and why, and the order you gave, top first.
