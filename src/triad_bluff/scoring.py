"""The single scoring implementation used by games, reports, and replays."""

from __future__ import annotations

BASE_POINTS = (5.0, 3.0, 2.0, 1.0)


def points_for(placements: list[int], unfinished: list[int], reason: str) -> dict[int, float]:
    """Return points for every seat, including partial cap ties."""
    points = {seat: BASE_POINTS[i] for i, seat in enumerate(placements)}
    if not unfinished:
        return {seat: points.get(seat, 0.0) for seat in range(4)}
    remaining = sum(BASE_POINTS[len(placements):])
    share = remaining / len(unfinished)
    for seat in unfinished:
        points[seat] = share
    return {seat: points.get(seat, 0.0) for seat in range(4)}


def rank_points(points: dict[int, float]) -> list[int]:
    return sorted(points, key=lambda seat: (-points[seat], seat))
