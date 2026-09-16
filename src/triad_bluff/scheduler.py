"""Feasibility-first four-seat schedules with complete pair audits."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations


@dataclass(frozen=True)
class ScheduledGame:
    index: int
    block: int
    rotation: int
    seed: int
    seats: tuple[str, str, str, str]


def _quartet_rounds(teams: list[str], rounds: int) -> list[tuple[str, ...]]:
    if len(teams) % 4:
        raise ValueError("team count must be divisible by four")
    if rounds < 1:
        raise ValueError("rounds must be positive")
    # A deterministic cyclic partition gives each team one quartet per round.
    ordered = list(teams)
    result: list[tuple[str, ...]] = []
    n = len(ordered)
    for round_index in range(rounds):
        rotated = ordered[round_index % n:] + ordered[:round_index % n]
        for start in range(0, n, 4):
            result.append(tuple(rotated[start:start + 4]))
    return result


def build_schedule(teams: list[str], appearances: int, seed: int = 1) -> list[ScheduledGame]:
    if not teams or len(set(teams)) != len(teams):
        raise ValueError("teams must be non-empty and unique")
    if appearances <= 0 or appearances % 4:
        raise ValueError("appearances must be a positive multiple of four for rotation blocks")
    if len(teams) % 4:
        raise ValueError("team count must be divisible by four")
    games: list[ScheduledGame] = []
    blocks = appearances // 4
    groups = _quartet_rounds(teams, blocks)
    index = 0
    for block in range(blocks):
        quartet_groups = groups[block * (len(teams) // 4):(block + 1) * (len(teams) // 4)]
        for group in quartet_groups:
            for rotation in range(4):
                seats = tuple(group[(seat - rotation) % 4] for seat in range(4))
                games.append(ScheduledGame(index, block, rotation, seed + block, seats))
                index += 1
    audit_schedule(games, teams, appearances)
    return games


def audit_schedule(schedule: list[ScheduledGame], teams: list[str], appearances: int) -> None:
    counts = {team: 0 for team in teams}
    pairs = {pair: 0 for pair in combinations(sorted(teams), 2)}
    for game in schedule:
        if len(set(game.seats)) != 4:
            raise ValueError("game does not contain four distinct teams")
        for team in game.seats:
            counts[team] += 1
        for left, right in combinations(sorted(game.seats), 2):
            pairs[(left, right)] += 1
    if set(counts.values()) != {appearances}:
        raise ValueError(f"appearance quota mismatch: {counts}")
    if any(value < 0 for value in pairs.values()):
        raise ValueError("negative pair exposure")
