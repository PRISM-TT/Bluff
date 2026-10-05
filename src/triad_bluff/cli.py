"""CLI for bounded parallel simulation, protocol matches, and tournaments."""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from pathlib import Path

from .baselines import HeuristicAgent, RandomAgent, TruthfulAgent
from .concurrency import bounded_map
from .engine import GameConfig
from .resources import HostAdmission
from .scheduler import build_schedule
from .simulator import run_game
from .worker import MatchJob, Worker


def positive_int(raw: str) -> int:
    value = int(raw)
    if value < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return value


def _execution_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--concurrency", type=positive_int, default=1)
    parser.add_argument("--max-turns", type=positive_int, default=1000)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--artifacts", type=Path)
    parser.add_argument("--host-cpus", type=float, default=9.0)
    parser.add_argument("--host-ram-gib", type=float, default=50.0)
    parser.add_argument("--host-gpu-gib", type=float, default=48.0)
    parser.add_argument("--backend", choices=["docker", "local"], default="docker")
    parser.add_argument("--trusted-development", action="store_true")
    parser.add_argument("--gpu", action="store_true")


def _simulate(args: argparse.Namespace) -> int:
    def one(index: int):
        seed = args.seed + index
        if args.agents == "random":
            agents = [RandomAgent(seed + seat) for seat in range(4)]
        elif args.agents == "truthful":
            agents = [TruthfulAgent() for _ in range(4)]
        else:
            agents = [
                HeuristicAgent(seed + seat) if seat % 2 == 0 else TruthfulAgent()
                for seat in range(4)
            ]
        result = run_game(seed, agents, GameConfig(args.max_turns), f"simulate-{index}")
        return seed, {
            "outcome": result.outcome.to_dict(),
            "fallbacks": result.fallbacks,
        }

    for seed, payload in bounded_map(one, range(args.games), args.concurrency):
        if args.games == 1:
            print(json.dumps(payload, indent=2))
        else:
            print(json.dumps({"seed": seed, **payload}))
    return 0


def _matches(args: argparse.Namespace) -> int:
    if args.command == "match":
        if args.backend == "docker":
            entries = args.image or []
        else:
            entries = [shlex.split(cmd) for cmd in args.cmd or []]
        if len(entries) == 1:
            entries = entries * 4
        if len(entries) != 4 or any(not entry for entry in entries):
            raise ValueError(
                "provide one or four --image values (Docker) or --cmd values (local)"
            )
        jobs = (
            MatchJob(
                f"match-{i}",
                args.seed + i,
                dict(enumerate(entries)),
                GameConfig(args.max_turns),
                args.backend,
                args.trusted_development,
                args.timeout,
                args.gpu,
            )
            for i in range(args.games)
        )
    else:
        entries = json.loads(args.entries.read_text(encoding="utf-8"))
        if not isinstance(entries, dict):
            raise ValueError(
                "entries must be an object mapping team IDs to images or argv arrays"
            )
        schedule = build_schedule(sorted(entries), args.appearances, args.seed)
        jobs = (
            MatchJob(
                f"{args.eval_id}-g{game.index}",
                game.seed,
                {seat: entries[team] for seat, team in enumerate(game.seats)},
                GameConfig(args.max_turns),
                args.backend,
                args.trusted_development,
                args.timeout,
                args.gpu,
            )
            for game in schedule
        )
    if args.backend == "local" and not args.trusted_development:
        raise ValueError("local execution requires --trusted-development")
    if args.timeout <= 0:
        raise ValueError("timeout must be positive")
    admission = HostAdmission(
        args.concurrency,
        args.artifacts.resolve() / ".host-admission" if args.artifacts else None,
    )
    try:
        worker = Worker(
            admission,
            host_cpus=args.host_cpus,
            host_ram_gib=args.host_ram_gib,
            host_gpu_gib=args.host_gpu_gib,
        )
        failures = done = 0
        for execution in worker.run(jobs, args.artifacts):
            if execution.error:
                failures += 1
                print(
                    json.dumps({"game_id": execution.game_id, "error": execution.error})
                )
            else:
                done += 1
                print(
                    json.dumps(
                        {
                            "game_id": execution.game_id,
                            "outcome": execution.result.state.outcome.to_dict(),
                            "fallbacks": execution.result.fallbacks,
                        }
                    )
                )
        print(json.dumps({"done": done, "failed": failures}))
        return 1 if failures else 0
    finally:
        admission.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="triad-bluff")
    sub = parser.add_subparsers(dest="command", required=True)
    simulate = sub.add_parser("simulate")
    simulate.add_argument("--seed", type=int, default=0)
    simulate.add_argument("--max-turns", type=positive_int, default=1000)
    simulate.add_argument(
        "--agents", choices=["mixed", "random", "truthful"], default="mixed"
    )
    simulate.add_argument("--games", type=positive_int, default=1)
    simulate.add_argument("--concurrency", type=positive_int, default=1)
    simulate.set_defaults(func=_simulate)
    match = sub.add_parser("match")
    _execution_options(match)
    match.add_argument(
        "--cmd",
        action="append",
        help="one command for all seats, or four seat commands",
    )
    match.add_argument(
        "--image",
        action="append",
        help="one frozen image for all seats, or four images",
    )
    match.add_argument("--seed", type=int, default=0)
    match.add_argument("--games", type=positive_int, default=1)
    match.set_defaults(func=_matches)
    evaluate = sub.add_parser("evaluate")
    _execution_options(evaluate)
    evaluate.add_argument("--entries", type=Path, required=True)
    evaluate.add_argument("--appearances", type=positive_int, required=True)
    evaluate.add_argument("--seed", type=int, default=1)
    evaluate.add_argument("--eval-id", default="final")
    evaluate.set_defaults(func=_matches)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, TypeError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
