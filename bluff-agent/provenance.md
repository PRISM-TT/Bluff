# Provenance

The protocol adapter, protocol module, schemas, and VENDOR manifests were
already present in this submission and derive from the local bluffSDK.
Their recorded hashes are checked using the SDK's check_contract.py against
this submission directory. They were not modified during this update.

The pre-update participant policy is preserved at
`../evaluation/before/strategy.py`. The 2026-10-06 update changes only the
participant strategy and adds documentation and development verification.
It replaces speculative mixed-rank shedding with truthful group shedding
and estimates bluff rates from entitled public challenge observations.

No external code, third-party dependencies, pretrained weights, or training
data were added. The local evaluator and benchmark are used only by the
development scripts outside the submitted runtime source. The baseline
50-game report is preserved under `../evaluation/before/`.

The subsequent event-runtime update intentionally regenerates the vendored
protocol and schema copies from the organizer contract, updates VENDOR hashes
to event-runtime-v2, adjusts multi-deck/player strategy assumptions, and
standardizes Docker labels and UID. See ../CHANGELOG.md for the complete record.
This later change supersedes the earlier statement about unchanged protocol
files for the initial strategy-only improvement.
