"""Bounded practice helper; final evaluation uses frozen images separately."""

from __future__ import annotations

from .baselines import HeuristicAgent, RandomAgent, TruthfulAgent
from .engine import GameConfig
from .simulator import SimulationResult, run_game


def practice_game(seed: int = 0, max_turns: int = 1000) -> SimulationResult:
    agents = [HeuristicAgent(seed + i) if i % 2 == 0 else TruthfulAgent() for i in range(4)]
    return run_game(seed, agents, GameConfig(max_turns=max_turns), "practice")


def baseline_game(seed: int = 0, max_turns: int = 1000) -> SimulationResult:
    return run_game(seed, [RandomAgent(seed + i) for i in range(4)], GameConfig(max_turns=max_turns), "baseline")
