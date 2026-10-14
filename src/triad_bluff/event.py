"""Resumable organizer runtime: frozen Docker entries play other entries."""

import argparse
import hashlib
import json
import os
import secrets
import uuid
from contextlib import nullcontext
from dataclasses import asdict, replace
from pathlib import Path

from . import engine, protocol
from .local_runner import AgentProcess, InfrastructureError
from .replay import atomic_write_json, organizer_trace
from .resources import HostAdmission, ResourceLimits, ResourcePool
from .scheduler import audit_schedule, build_schedule
from .submissions import docker_available, docker_run_command, inspect_image
from .worker import MatchJob, Worker


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def runtime_fingerprint():
    return digest(
        {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(__file__).parent.glob("*.py"))
        }
    )


def preflight(submission, config, pool, admission=None):
    with admission.startup() if admission else nullcontext():
        return _preflight(submission, config, pool)


def _preflight(submission, config, pool):
    """Exercise initialize/place/challenge/done under the real Docker boundary."""
    lease = pool.acquire([submission.limits])
    if lease is None:
        raise RuntimeError("preflight host resources unavailable")
    token, devices = lease
    process = None
    try:
        process = AgentProcess(
            docker_run_command(
                submission.image,
                0,
                submission.limits,
                bool(submission.limits.gpu_bytes),
                devices[0],
            )
        )
        fixture = replace(config, max_turns=2)
        state = engine.new_game(fixture, 173)
        state.current_seat = 0
        game_id = uuid.uuid4().hex
        counter = 0
        checkpoint = None

        def exchange(message, kind, timeout):
            response = process.request(message, timeout)
            error = protocol.validate_agent_response(
                response, kind, message["request_id"]
            )
            if error:
                raise ValueError(error)
            return response

        def rid():
            nonlocal counter
            counter += 1
            return protocol.make_request_id(game_id, counter)

        reply = exchange(
            protocol.build_initialize(game_id, 0, rid(), 2, config=fixture.to_dict()),
            "ready",
            submission.limits.startup_seconds,
        )
        checkpoint = reply.get("agent_state")
        report = {"ready_state": checkpoint, "action_states": []}
        decision = engine.next_decision(state)
        reply = exchange(
            protocol.build_act(game_id, rid(), engine.observe(state, 0), checkpoint),
            "action",
            submission.limits.decision_seconds,
        )
        action = engine.decode_action(state, decision, reply["action"])
        checkpoint = reply.get("agent_state", checkpoint)
        report["action_states"].append(checkpoint)
        assert engine.step(state, decision, action).ok
        while state.phase == engine.CHALLENGE:
            decision = engine.next_decision(state)
            assert engine.step(state, decision, engine.EngineAction("accept")).ok
        decision = engine.next_decision(state)
        hand = engine.observe(state, decision.seat)["hand"]
        assert engine.step(
            state,
            decision,
            engine.EngineAction("place", (hand[0]["card_ref"],), hand[0]["rank"]),
        ).ok
        while state.phase == engine.CHALLENGE:
            decision = engine.next_decision(state)
            if decision.seat == 0:
                reply = exchange(
                    protocol.build_act(
                        game_id, rid(), engine.observe(state, 0), checkpoint
                    ),
                    "action",
                    submission.limits.decision_seconds,
                )
                action = engine.decode_action(state, decision, reply["action"])
                checkpoint = reply.get("agent_state", checkpoint)
                report["action_states"].append(checkpoint)
            else:
                action = engine.EngineAction("accept")
            assert engine.step(state, decision, action).ok
        exchange(
            protocol.build_game_over(
                game_id, rid(), state.outcome.to_dict(), engine.observe(state, 0)
            ),
            "done",
            submission.limits.decision_seconds,
        )
        report["lifecycle_passed"] = True
        return report
    finally:
        if process:
            process.close()  # Failure quarantines the reservation until operator cleanup.
        pool.release(token)


def scoreboard(results, teams):
    rows = []
    for team in teams:
        games = [r for r in results if team in r["points"]]
        total = sum(r["points"][team] for r in games)
        rows.append(
            {
                "team": team,
                "games": len(games),
                "total_points": total,
                "mean_points": total / len(games) if games else 0.0,
                "wins": sum(r["winner"] == team for r in games),
                "fallbacks": sum(r["fallbacks"].get(team, 0) for r in games),
            }
        )
    ordered = sorted(rows, key=lambda row: (-row["mean_points"], row["team"]))
    tiers = []
    for row in ordered:
        if not tiers or row["mean_points"] != tiers[-1][0]["mean_points"]:
            tiers.append([row])
        else:
            tiers[-1].append(row)

    def victories_against(team, opponents):
        if not opponents:
            return 0
        wins = 0
        for result in results:
            seats = result["seats"]
            if team not in seats:
                continue
            own_points = result["points"][team]
            for opponent in opponents:
                if opponent in seats and own_points > result["points"][opponent]:
                    wins += 1
        return wins

    ranked = []
    next_rank = 1
    for index, tier in enumerate(tiers):
        if len(tier) > 1:
            if index == 0:
                reference_tier = tiers[1] if len(tiers) > 1 else []
            else:
                reference_tier = [ranked[-1]]
            reference_teams = [row["team"] for row in reference_tier]
            tier.sort(
                key=lambda row: (
                    -victories_against(row["team"], reference_teams),
                    -row["wins"],
                    row["team"],
                )
            )
        for row in tier:
            row["rank"] = next_rank
            ranked.append(row)
            next_rank += 1
    return ranked


def run_event(manifest, output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    lock = output / ".event.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise RuntimeError(
            "event directory locked; verify prior worker is stopped before removing stale .event.lock"
        ) from exc
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(str(os.getpid()))
        return _run_event(manifest, output)
    finally:
        lock.unlink()


def _run_event(manifest, output):
    if not docker_available():
        raise RuntimeError("Docker CLI and a running Linux Docker daemon are required")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    game = dict(manifest.get("game", {}))
    if "position_points" in game:
        game["position_points"] = tuple(game["position_points"])
    config = engine.GameConfig(**game)
    appearances = manifest.get("appearances", 100)
    entries = manifest["teams"]
    teams = [entry["team"] for entry in entries]
    if len(set(teams)) != len(teams):
        raise ValueError("duplicate team identities")
    workers = manifest.get("workers", 1)
    if type(workers) is not int or not 1 <= workers <= 64:
        raise ValueError("workers must be integer from 1 to 64")
    policy = ResourceLimits(**manifest.get("agent_policy", {}))
    host = manifest["host"]
    pool = ResourcePool(**host)
    admission = None
    try:
        admission = HostAdmission(
            workers,
            Path(host["lock_dir"]) / "admission" if host.get("lock_dir") else None,
        )
        return _dispatch_event(
            manifest,
            output,
            config,
            appearances,
            entries,
            teams,
            workers,
            policy,
            pool,
            admission,
        )
    finally:
        if admission is not None:
            admission.close()
        pool.close()


def _dispatch_event(
    manifest,
    output,
    config,
    appearances,
    entries,
    teams,
    workers,
    policy,
    pool,
    admission,
):
    identity = {"manifest": digest(manifest), "runtime": runtime_fingerprint()}
    plan_path = output / "private-plan.json"
    if plan_path.exists():
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        if plan["identity"] != identity:
            raise ValueError("resume rejected: event configuration or runtime changed")
    else:
        schedule_seed = manifest.get("schedule_seed", secrets.randbits(256))
        schedule = build_schedule(teams, appearances, schedule_seed, config.players)
        plan = {
            "identity": identity,
            "event_id": uuid.uuid4().hex,
            "schedule_seed": schedule_seed,
            "config": config.to_dict(),
            "games": [asdict(g) for g in schedule],
            "audit": audit_schedule(schedule, teams, appearances, config.players),
        }
        atomic_write_json(plan_path, plan)
    # Reinspect/preflight every submitted digest, including on resume.
    approved_bases = manifest.get("approved_bases", [])
    if not isinstance(approved_bases, list):
        raise TypeError("approved_bases must be a list of immutable base digests")
    # Inspect each distinct image once; cloned teams can share its frozen bytes.
    inspected = {
        image: inspect_image(image, policy, approved_bases=approved_bases)
        if approved_bases else inspect_image(image, policy)
        for image in dict.fromkeys(entry["image"] for entry in entries)
    }
    submissions = {entry["team"]: inspected[entry["image"]] for entry in entries}
    for item in submissions.values():
        preflight(item, config, pool, admission)
    # Fail before launching matches if any complete table cannot fit the host.
    for scheduled in plan["games"]:
        pool.check_capacity([submissions[t].limits for t in scheduled["seats"]])
    runtime = {
        "init_timeout": policy.startup_seconds,
        "max_restarts": 2,
        "match_timeout": 600.0,
        "stdout_limit": 64 * 1024**2,
    }
    runtime.update(manifest.get("runtime", {}))
    results = []
    pending = []
    plan_id = digest(plan)
    for scheduled in plan["games"]:
        path = output / "results" / f"{scheduled['index']:06}.json"
        if path.exists():
            result = json.loads(path.read_text(encoding="utf-8"))
            if (
                result.get("plan_id") != plan_id
                or result.get("game") != scheduled["index"]
                or result.get("seats") != scheduled["seats"]
            ):
                raise ValueError("resume result does not match frozen schedule")
            trace_path = output / "traces" / f"{scheduled['index']:06}.json"
            if (
                not trace_path.exists()
                or hashlib.sha256(trace_path.read_bytes()).hexdigest()
                != result["trace_sha256"]
            ):
                raise ValueError("accepted result trace missing or altered")
            trace = json.loads(trace_path.read_text(encoding="utf-8"))
            outcome = trace["outcome"]
            expected_points = {
                team: outcome["points"][str(seat)]
                for seat, team in enumerate(scheduled["seats"])
            }
            winner = (
                scheduled["seats"][outcome["placements"][0]]
                if outcome["placements"]
                else None
            )
            if (
                result["outcome"] != outcome
                or result["points"] != expected_points
                or result["winner"] != winner
                or trace["seed"] != scheduled["seed"]
                or trace["config"] != plan["config"]
                or result["image_ids"]
                != {team: submissions[team].image_id for team in scheduled["seats"]}
            ):
                raise ValueError(
                    "accepted result differs from its frozen trace or images"
                )
            results.append(result)
        else:
            pending.append(scheduled)

    def job(scheduled):
        game_id = plan["event_id"] + "-g" + str(scheduled["index"])
        images = {
            seat: submissions[team] for seat, team in enumerate(scheduled["seats"])
        }
        return MatchJob(
            game_id,
            scheduled["seed"],
            images,
            config,
            backend="docker",
            timeout=policy.decision_seconds,
        )

    def accept(scheduled, result):
        trace_path = output / "traces" / f"{scheduled['index']:06}.json"
        atomic_write_json(trace_path, organizer_trace(result.state))
        outcome = result.state.outcome
        winner = (
            scheduled["seats"][outcome.placements[0]] if outcome.placements else None
        )
        record = {
            "plan_id": plan_id,
            "game": scheduled["index"],
            "seats": scheduled["seats"],
            "points": {
                team: outcome.points[seat]
                for seat, team in enumerate(scheduled["seats"])
            },
            "winner": winner,
            "outcome": outcome.to_dict(),
            "fallbacks": {
                team: result.fallbacks[seat]
                for seat, team in enumerate(scheduled["seats"])
            },
            "faults": result.faults,
            "turns": result.state.turn_count,
            "latencies": {
                team: result.latencies[seat]
                for seat, team in enumerate(scheduled["seats"])
            },
            "image_ids": {
                team: submissions[team].image_id for team in scheduled["seats"]
            },
            "trace_sha256": hashlib.sha256(trace_path.read_bytes()).hexdigest(),
        }
        atomic_write_json(output / "results" / f"{scheduled['index']:06}.json", record)
        return record

    # Use the same bounded dispatcher and startup admission as match/evaluate.
    dispatcher = Worker(admission, resource_pool=pool, policy=policy, runtime=runtime)
    executions = dispatcher.run(job(scheduled) for scheduled in pending)
    try:
        for scheduled, execution in zip(pending, executions):
            if execution.error:
                raise InfrastructureError(execution.error)
            results.append(accept(scheduled, execution.result))
            print(f"{len(results)}/{len(plan['games'])} games accepted", flush=True)
            atomic_write_json(output / "standings.json", scoreboard(results, teams))
    finally:
        executions.close()
    standings = scoreboard(results, teams)
    atomic_write_json(output / "standings.json", standings)
    return standings


def main():
    parser = argparse.ArgumentParser(
        description="Run frozen participant images against one another"
    )
    parser.add_argument("manifest", type=Path)
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="organizer-private directory; also used for resume",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            run_event(
                json.loads(args.manifest.read_text(encoding="utf-8")), args.output
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
