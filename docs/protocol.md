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
