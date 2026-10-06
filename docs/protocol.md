# Triad Bluff protocol 1.0

Transport is newline-delimited JSON over stdin/stdout. Stdout is protocol-only;
diagnostics belong on stderr. Every response echoes `request_id`.

The participant hook returns `(action, checkpoint)`, where actions are semantic
objects:

```json
{"type":"place","card_refs":["h0","h3"],"claimed_rank":"K"}
{"type":"challenge"}
{"type":"accept"}
```

`count` is derived from `card_refs`. References are request-local and sorted by
rank/suit. The engine rejects stale references, duplicate cards, unknown cards,
wrong phases, invalid ranks, extra fields, oversized checkpoints, and malformed
wire messages. A fault receives a deterministic legal fallback and may try again
on a later decision.

The agent sees its hand, public events, its private events, current hand counts,
the latest public claim, and the challenge priority. It never sees another hand,
the seed, internal card IDs, sealed votes, hidden pile faces, or fallback
diagnostics. All eligible challengers are queried even after one has chosen to
challenge; clockwise priority selects the challenger after the sealed window.

Runtime 2 keeps wire protocol 1.0 and adds public configuration to
`initialize.config` and `observation.game_config`: `players`, `decks`,
`max_turns`, `position_points`, and `max_batch=4`. Missing player/deck counts
in legacy fixtures default to four/one. Official images declare runtime 2
labels and undergo lifecycle preflight.

Messages are bounded to 4 MiB, checkpoints to 1 MiB, and retained stderr to
10 MiB per process attempt. JSON values must be finite; duplicate keys,
NaN/Infinity, and floating-point overflow are rejected. Writing a request and
reading its reply share one deadline. Startup admission waits count toward
the overall match deadline. Faulting agents get bounded restarts and receive
their last accepted checkpoint; a fresh initializer cannot replace it.
See [event runtime](event-runtime.md) for total stdout budgets and cleanup.
