# Triad Bluff v1 — draft event rules

Runtime 2 adds configurable 4–8-player, 1–8-deck events and per-position points.
The four-player/single-deck descriptions below are defaults. The runtime's
chosen configuration overrides setup, rank-copy counts, finish count, scoring,
and fault/restart budgets; see [the operator guide](event-runtime.md).

Status: proposed defaults for implementation, not yet a frozen competition release.
The user's confirmed mechanic is a declared rank/count, face-down cards, and a
challenge whose loser takes the entire pile. The precise defaults below complete
that mechanic; they are not claims about a universal official Bluff rulebook.

## 1. Setup

- Four seats, numbered 0–3, with clockwise play.
- Standard 52-card deck, four suits, ranks A, 2, …, 10, J, Q, K; no jokers.
- Shuffle with the engine's private seeded RNG and deal all cards round-robin:
  13 per seat. Choose the starting seat using that same private RNG.
- No draw deck. The pile starts empty. Suits identify cards but have no gameplay effect.
- All agents start fresh each game. No persistent learning between evaluation games.

## 2. Placement

The active player must place 1–4 distinct cards from their hand face down and
declare any one rank. No prescribed rank cycle is used in this draft.

The public count is the actual number placed. Participants may lie about ranks,
but cannot lie about the number of cards or submit cards they do not own.

Examples:

- Claim three Kings; place K♣, K♥, K♦: truthful.
- Claim three Kings; place K♣, 2♥, 9♦: a bluff.
- Claim three Kings but supply only two card references: an invalid action,
  handled by the runtime fallback rather than by a Bluff challenge.

Players may bluff even if they could play truthfully. There is no placement-pass
action. Removing the cards starts a challenge window; an empty hand at this point
is only a provisional finish.

## 3. Who may challenge

Every unfinished opponent of the player who just placed cards may choose
`challenge` or `accept`. Finished players and the placing player do not vote.

Choices are sealed until the window closes. The organizer queries each eligible
opponent once, in clockwise order from the placing player, against the same public
claim snapshot. Earlier choices are not included in later observations. Every
eligible opponent is queried even if an earlier opponent chose to challenge.

If multiple opponents challenge, select the first in clockwise order from the
placing player. Response latency never determines priority. The other challengers
do not receive a penalty and their choices remain private.

This is a turn-based digital adaptation of calling a bluff; it deliberately
avoids racing network responses. Seat rotation balances priority over games.
Protocol privacy does not claim to eliminate all shared-host timing side channels.

## 4. Resolve the latest batch

Only the latest batch is tested. Earlier unchallenged batches are never inspected
for truth, even when their cards are part of the pile being picked up.

- No selected challenger: accept the claim without revealing the batch; leave
  every card on the pile.
- Selected challenger: reveal the latest batch publicly. If every card matches
  the declared rank, the challenger takes the entire pile. If any card differs,
  the placing player takes the entire pile.
- A challenged pile becomes empty after pickup.
- Reveal only the latest batch publicly. The pickup recipient privately learns
  all acquired card faces; earlier pile cards remain hidden from other players.

Example: the pile contains eight older cards and a newly claimed batch of two
Queens. A successful challenge makes the liar take ten cards, not two. If that
batch is truthful, the challenger takes those ten cards.

The next placement belongs to the next unfinished seat clockwise from the player
who placed the batch, regardless of which player picked up. A challenge does not
create an extra placement turn, reset a rank cycle, or skip the pickup recipient.

## 5. Finishing and placements

- Confirm a finish only after the player's last batch is accepted or challenged
  and found truthful. A player caught bluffing on their last cards picks up and
  stays in the game.
- Record finishes in order. Finished players take no further placement or
  challenge decisions.
- Continue until three players have finished; automatically place the remaining
  player fourth. Record the final pile and hands for audit without another action.
- A truthful final batch can both penalize a challenger and confirm the placer’s
  finish. Apply the pickup before recording that finish.

## 6. Limits and scoring

Proposed maximum: 1,000 resolved placement turns. This is configurable before a
run, frozen in its manifest, and subject to capacity measurements.

Always resolve the final allowed turn's challenge window before applying the
limit. Finishing on that turn counts. A normal fourth-placement termination takes
precedence over a turn-limit outcome.

Normal placement points match current UNO: first 5, second 3, third 2, fourth 1.
At the limit, preserve confirmed placements and divide the points for remaining
places equally among unfinished players:

| Confirmed finishers | Points at the limit |
|---|---|
| None | 2.75 each |
| First only | First keeps 5; remaining three get 2 each |
| First and second | They keep 5 and 3; remaining two get 1.5 each |

This policy matches the current UNO event scorer: confirmed finishes stand and
only unfinished players share the remaining placement points. Older UNO legacy
scoring artifacts may show 2.75 for every player on a partial turn-limit draw;
they do not define current event scoring. Do not rank unfinished players by hand
size. Every game allocates a total of 11 points.

## 7. Fault fallback

- Placement fault: place one card of the lowest rank in the current hand, break
  ties by clubs, diamonds, hearts, spades, and declare that card's actual rank.
- Challenge fault: `accept` for that opponent.
- Fallback is deterministic and legal. It is not a separate cheating penalty.
- Retry the agent on future decisions, with no three-strike replacement rule.
- Do not publish a fallback flag, diagnostics, or response timing to opponents:
  a published truthful-fallback flag would reveal the latest batch's truth.

The runtime distinguishes a valid strategic bluff from malformed or illegal
protocol output. A lie permitted by the game is never a protocol fault.

## 8. Information policy

Public: placement order; claimed ranks/counts; hand counts; pile size; selected
challenger; latest-batch reveal after a challenge; truth result; pickup recipient
and count; confirmed finishes and final result.

Private to a seat: its initial hand, current hand, its placed batch faces, all
cards it picks up, its own challenge choices, and its accepted checkpoint.

Organizer only: shuffle seed and RNG state, every hand, unexposed pile contents,
other seats' private events/checkpoints, sealed votes, internal card identities,
submission identities, detailed faults/timing, and complete action trace.

An accepted unchallenged claim is not evidence that its cards matched the rank.
