"""Evaluation result helpers shared by worker and reports."""

from __future__ import annotations

import statistics
from typing import Any


def standings(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    totals: dict[str, list[float]] = {}
    for result in results:
        for team, points in result.get("points", {}).items():
            totals.setdefault(team, []).append(float(points))
    rows = [{"team": team, "games": len(points), "mean_points": statistics.fmean(points) if points else 0.0} for team, points in totals.items()]
    rows.sort(key=lambda row: (-row["mean_points"], row["team"]))
    return rows
