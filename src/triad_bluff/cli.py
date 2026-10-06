"""Command-line local simulator and protocol diagnostics."""

from __future__ import annotations

import argparse
import json

from .baselines import HeuristicAgent, RandomAgent, TruthfulAgent
from .engine import GameConfig
from .simulator import run_game


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["simulate"])
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--max-turns", type=int, default=1000)
    parser.add_argument("--players", type=int, default=4)
    parser.add_argument("--decks", type=int, default=1)
    parser.add_argument("--points", type=float, nargs="+", help="one reward per finishing position")
    parser.add_argument("--agents", choices=["mixed", "random", "truthful"], default="mixed")
    args = parser.parse_args()
    if args.agents == "random":
        agents = [RandomAgent(args.seed + seat) for seat in range(args.players)]
    elif args.agents == "truthful":
        agents = [TruthfulAgent() for _ in range(args.players)]
    else:
        agents = [HeuristicAgent(args.seed + seat) if seat % 2 == 0 else TruthfulAgent() for seat in range(args.players)]
    result = run_game(args.seed, agents, GameConfig(args.max_turns, players=args.players, decks=args.decks,
                                                position_points=tuple(args.points) if args.points else None))
    print(json.dumps({"outcome": result.outcome.to_dict(), "fallbacks": result.fallbacks}, indent=2))


if __name__ == "__main__":
    main()
