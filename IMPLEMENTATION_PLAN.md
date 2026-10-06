# Event runtime implementation plan — 2026-10-06

Scope: run submitted Docker images against one another. No registration,
submission portal, image building service, or web application is included.

1. Configurable rules: 4–8 players, 1–8 decks, placement rewards, placement cap.
   Preserve default four-player/single-deck behavior. Randomize remainder-card
   recipients; retain four cards maximum per placement. Publish configuration
   to agents; never publish deck identities or shuffle seeds.
2. Scheduling: exact appearance quotas (100 by default), randomized opponents
   and seats, repeated-pair minimization, reproducible private scheduling seed,
   independent random deal seeds. Reject mathematically impossible quotas.
3. Docker standard: Linux image submitted by immutable SHA-256 digest; image
   labels declare protocol and CPU/GPU requirements. Exec-form ENTRYPOINT,
   UTF-8 newline JSON on stdin/stdout, SDK lifecycle, bundled dependencies and
   weights, non-root/read-only/offline operation. Organizer inspects labels and
   preflights the exact image under competition restrictions.
4. Process boundary: unique names, stdin forwarding, explicit container cleanup,
   bounded output readers, request-wide deadlines, startup-failure fallbacks,
   bounded restarts, checkpoint preservation, match-wide deadline.
5. ML allocation: validate per-image CPU/RAM/scratch requirements against event
   policy; reserve aggregate resources and exclusive configured GPU/MIG device
   identifiers. Never use --gpus all; never pretend to enforce VRAM with Docker.
6. Event execution: frozen input manifest and private schedule, preflight images,
   bounded parallel matches, atomic per-game results/traces, resumable execution,
   configuration/schedule/image identity validation, configurable standings.
7. SDK alignment: update Python/TypeScript contracts, vendored SDK copies,
   multi-deck impossibility checks, participant Docker template and checks.
8. Verification: engine/scoring/schedule tests, hostile process fixtures,
   allocation and Docker argument/cleanup tests, local event rehearsal, optional
   real Docker integration. Document unavailable integration instead of claiming
   a Docker rehearsal was performed.

Document implementation details, commands, test results, and compatibility in
CHANGELOG.md and Bluff/docs/event-runtime.md; publish the participant contract
in bluffSDK/docs/docker-submission.md.

## Completion record

All eight implementation stages are complete. Final local verification:
22 unittest cases, 21 passed and 1 real-Docker integration skipped; Python SDK
and TypeScript contract checks passed, benchmark lifecycle checks passed,
and TypeScript source lifecycle passed using Node's type stripping.
The final 100-team/100-appearance audit contains 2,500 games, all 4,950 pairs,
99 distinct opponents per team, and maximum pair repetition four.
Docker CLI/Desktop is unavailable here, so real container and GPU rehearsal
remains an operator-host verification step; it is not claimed as completed.
