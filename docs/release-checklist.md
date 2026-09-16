# v1 release checklist

- [ ] Organizer signs off the draft any-rank rules, 1,000-placement cap, and
  partial-tie points.
- [ ] Install the development extras and run evaluator, SDK, TypeScript, and
  benchmark checks.
- [ ] Validate every submission manifest, source archive hash, Docker build, and
  image content digest.
- [ ] Run initialization, placement, challenge, malformed-action, restart, and
  terminal-acknowledgement fixtures in Docker.
- [ ] Measure p50/p95/p99 response time, startup, RAM/VRAM, stderr, cleanup, and
  fallback rates on the official host.
- [ ] Freeze ruleset/protocol/engine/config/image/schedule/scoring/retry versions.
- [ ] Stop practice workers and run only captured image digests during finals.
- [ ] Verify public and seat-private replay authorization before publishing.
