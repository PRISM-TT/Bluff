"""CLI for bounded parallel simulation, protocol matches, and tournaments."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from pathlib import Path

from .baselines import HeuristicAgent, RandomAgent, TruthfulAgent
from .concurrency import bounded_map
from .engine import GameConfig
from .resources import HostAdmission, ResourceLimits, ResourcePool
from .scheduler import build_schedule
from .simulator import run_game
from .worker import MatchJob, Worker


def _split_command(command: str) -> list[str]:
    """Keep Windows path separators and accept quoted executable paths."""
    if os.name == "nt":
        return [
            part[1:-1] if part.startswith('"') and part.endswith('"') else part
            for part in shlex.split(command, posix=False)
        ]
    return shlex.split(command)


def positive_int(raw: str) -> int:
    value = int(raw)
    if value < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return value


def _game_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--max-turns", type=positive_int, default=1000)
    parser.add_argument("--players", type=int, choices=range(4, 9), default=4)
    parser.add_argument("--decks", type=int, choices=range(1, 9), default=1)
    parser.add_argument(
        "--points", type=float, nargs="+", help="one reward per finishing position"
    )


def _config(args: argparse.Namespace) -> GameConfig:
    return GameConfig(
        args.max_turns,
        players=args.players,
        decks=args.decks,
        position_points=tuple(args.points) if args.points else None,
    )


def _execution_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--concurrency", type=positive_int, default=1)
    _game_options(parser)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--artifacts", type=Path)
    parser.add_argument("--host-cpus", type=float, default=9.0)
    parser.add_argument("--host-ram-gib", type=float, default=50.0)
    parser.add_argument("--host-gpu-gib", type=float, default=48.0)
    parser.add_argument("--backend", choices=["docker", "local"], default="docker")
    parser.add_argument(
        "--approved-base", action="append", default=[],
        help="organizer-approved dependency base digest; repeat for multiple bases",
    )
    parser.add_argument("--trusted-development", action="store_true")
    parser.add_argument(
        "--gpu", action="store_true", help="allow GPU images up to 1 GiB VRAM each"
    )
    parser.add_argument(
        "--gpu-device",
        action="append",
        default=[],
        metavar="ID=GIB",
        help="physical GPU/MIG identifier and measured memory capacity",
    )
    parser.add_argument("--host-scratch-gib", type=float, default=10.0)
    parser.add_argument(
        "--gpu-mode", choices=("exclusive", "shared"), default="exclusive"
    )
    parser.add_argument("--gpu-max-agents-per-device", type=positive_int, default=4)
    parser.add_argument("--gpu-memory-fraction", type=float, default=0.8)
    parser.add_argument(
        "--host-lock-dir",
        type=Path,
        help="shared resource ledger directory for all dispatchers on this host",
    )


def _simulate(args: argparse.Namespace) -> int:
    def one(index: int):
        seed = args.seed + index
        if args.agents == "random":
            agents = [RandomAgent(seed + seat) for seat in range(args.players)]
        elif args.agents == "truthful":
            agents = [TruthfulAgent() for _ in range(args.players)]
        else:
            agents = [
                HeuristicAgent(seed + seat) if seat % 2 == 0 else TruthfulAgent()
                for seat in range(args.players)
            ]
        result = run_game(seed, agents, _config(args), f"simulate-{index}")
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
            entries = [_split_command(cmd) for cmd in args.cmd or []]
        if len(entries) == 1:
            entries = entries * args.players
        if len(entries) != args.players or any(not entry for entry in entries):
            raise ValueError("provide one entry or one per configured player")
        jobs = (
            MatchJob(
                f"match-{i}",
                args.seed + i,
                dict(enumerate(entries)),
                _config(args),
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
        schedule = build_schedule(
            sorted(entries), args.appearances, args.seed, args.players
        )
        jobs = (
            MatchJob(
                f"{args.eval_id}-g{game.index}",
                game.seed,
                {seat: entries[team] for seat, team in enumerate(game.seats)},
                _config(args),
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
        args.host_lock_dir / "admission"
        if args.host_lock_dir
        else args.artifacts.resolve() / ".host-admission"
        if args.artifacts
        else None,
    )
    pool = None
    try:
        policy = ResourceLimits(gpu_bytes=1024**3 if args.gpu else 0)
        if args.backend == "docker":
            from .submissions import inspect_image

            inspected = {}

            def inspect_entry(image):
                if image not in inspected:
                    inspected[image] = inspect_image(
                        image, policy, approved_bases=args.approved_base
                    )
                return inspected[image]

            # Jobs are lazy: they receive the inspected submissions below.
            if isinstance(entries, list):
                entries = [inspect_entry(image) for image in entries]
            else:
                entries = {team: inspect_entry(image) for team, image in entries.items()}
            devices = {}
            for raw in args.gpu_device:
                device, size = raw.rsplit("=", 1)
                if device in devices:
                    raise ValueError("duplicate GPU device identifier")
                devices[device] = int(float(size) * 1024**3)
            if args.gpu and not devices:
                raise ValueError(
                    "--gpu requires measured --gpu-device ID=GIB allocations"
                )
            if sum(devices.values()) > args.host_gpu_gib * 1024**3:
                raise ValueError("GPU device capacities exceed --host-gpu-gib")
            pool = ResourcePool(
                args.host_cpus,
                int(args.host_ram_gib * 1024**3),
                int(args.host_scratch_gib * 1024**3),
                devices,
                gpu_mode=args.gpu_mode,
                gpu_max_agents_per_device=args.gpu_max_agents_per_device,
                gpu_memory_fraction=args.gpu_memory_fraction,
                lock_dir=args.host_lock_dir
                or (
                    args.artifacts.resolve() / ".host-resources"
                    if args.artifacts
                    else None
                ),
            )
        worker = Worker(
            admission,
            host_cpus=args.host_cpus,
            host_ram_gib=args.host_ram_gib,
            host_gpu_gib=args.host_gpu_gib,
            resource_pool=pool,
            policy=policy,
            host_scratch_gib=args.host_scratch_gib,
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
        if pool is not None:
            pool.close()


def _event(args: argparse.Namespace) -> int:
    from .event import run_event

    standings = run_event(
        json.loads(args.manifest.read_text(encoding="utf-8")), args.output
    )
    print(json.dumps(standings, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="triad-bluff")
    sub = parser.add_subparsers(dest="command", required=True)
    simulate = sub.add_parser("simulate")
    simulate.add_argument("--seed", type=int, default=0)
    _game_options(simulate)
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
        help="one command for all seats, or one per configured seat",
    )
    match.add_argument(
        "--image",
        action="append",
        help="one frozen image for all seats, or one per configured seat",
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
    event = sub.add_parser(
        "event", help="preflight and run a resumable Docker tournament"
    )
    event.add_argument("manifest", type=Path)
    event.add_argument("--output", type=Path, required=True)
    event.set_defaults(func=_event)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, TypeError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
