# Triad Bluff agent

Run `python src/agent.py` from this directory. Input/output use the SDK's
newline-JSON protocol 1.0; stdout is reserved for protocol messages.

The entrypoint loads `src/strategy.py`. It sheds the largest truthful rank
group (one to four current card references), avoiding mixed-rank final
batches. Challenges use logically impossible rank counts and per-opponent,
per-batch-size statistics from publicly revealed challenge results. A large
pile increases pickup risk rather than being treated as evidence of lying.
Unchallenged claims are never counted as known truths. Conservative priors
favor safe shedding before sufficient opponent evidence is available.

The policy uses only its supplied observation and optional JSON checkpoint.
It now reads deck count for impossibility checks and profiles all configured
player seats. Its Dockerfile follows the runtime 2 resource-label/UID contract.
It does not import the evaluator or benchmark, use game seeds or opponent
identities, access other players' hands, retain card references across turns,
read/write files at runtime, or access the network. It is Python standard
library only, CPU only, and keeps a small JSON checkpoint. Dependencies are
listed in `requirements.txt` (none beyond Python).

From the parent workspace, run `python evaluation/check_agent.py` for SDK
lifecycle and contract checks, strategy regressions, and paired simulations.
Run `python run_matches.py --games 50 --mode mix --seed0 42 --save` for the
local subprocess benchmark.

The included Dockerfile uses Python 3.11 and runs as a non-root user. Local
checks do not certify an official competition submission: an immutable
repository URL, commit SHA and organizer Docker evaluation are still needed.
