"""Dependency-free event-runtime regression and hostile-agent tests."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from triad_bluff import engine, protocol
from triad_bluff.baselines import TruthfulAgent
from triad_bluff.event import preflight, run_event, scoreboard
from triad_bluff.local_runner import (
    AgentProcess,
    CleanupError,
    InfrastructureError,
    run_commands,
)
from triad_bluff.match_worker import run_docker_match
from triad_bluff.resources import ResourceLimits, ResourcePool
from triad_bluff.scheduler import audit_schedule, build_schedule
from triad_bluff.simulator import run_game
from triad_bluff.submissions import (
    ImageSubmission,
    docker_available,
    docker_run_command,
    inspect_image,
    resolve_backend,
)

ROOT = Path(__file__).resolve().parents[2]
ENGINE_ROOT = Path(__file__).resolve().parents[1]
SDK_ROOT = (
    ENGINE_ROOT / "bluffSDK"
    if (ENGINE_ROOT / "bluffSDK/src/agent.py").is_file()
    else ROOT / "bluffSDK"
)
SDK_AGENT = SDK_ROOT / "src/agent.py"
if not SDK_AGENT.is_file():
    SDK_AGENT = ENGINE_ROOT / "tests/fixture_agent.py"
IMAGE = "registry.example/team@sha256:" + "a" * 64


class RulesTests(unittest.TestCase):
    def test_players_decks_and_rewards(self):
        for players in range(4, 9):
            for decks in (1, 2, 8):
                rewards = tuple(10 * i for i in range(players, 0, -1))
                config = engine.GameConfig(
                    players=players, decks=decks, position_points=rewards
                )
                state = engine.new_game(config, 71)
                self.assertEqual(engine.total_cards(state), 52 * decks)
                sizes = list(map(len, state.hands))
                self.assertLessEqual(max(sizes) - min(sizes), 1)
                obs = engine.observe(state, players - 1)
                self.assertEqual(obs["game_config"]["decks"], decks)
                self.assertNotIn("seed", obs)
                result = run_game(71, [TruthfulAgent() for _ in range(players)], config)
                self.assertEqual(len(result.outcome.placements), players)
                self.assertEqual(sum(result.outcome.points.values()), sum(rewards))
                self.assertFalse(result.faults)

    def test_partial_ties_and_invalid_configs(self):
        result = run_game(
            1,
            [TruthfulAgent() for _ in range(6)],
            engine.GameConfig(
                1, players=6, decks=2, position_points=(12, 8, 6, 4, 2, 0)
            ),
        )
        self.assertAlmostEqual(sum(result.outcome.points.values()), 32)
        self.assertEqual(len(result.outcome.points), 6)
        for args in (
            {"players": 3},
            {"players": True},
            {"decks": 0},
            {"decks": 9},
            {"position_points": (1, 2, 3, 4)},
            {"position_points": (float("nan"), 3, 2, 1)},
        ):
            with self.assertRaises(ValueError):
                engine.GameConfig(**args)

    def test_multideck_impossibility_and_protocol(self):
        obs = {
            "phase": "CHALLENGE",
            "game_config": {"decks": 2},
            "hand": [{"rank": "K"}] * 5,
            "pending_claim": {"claimed_rank": "K", "count": 3},
        }
        self.assertEqual(TruthfulAgent().act(obs)["type"], "accept")
        obs["pending_claim"]["count"] = 4
        self.assertEqual(TruthfulAgent().act(obs)["type"], "challenge")
        msg = protocol.build_initialize(
            "opaque", 7, "x", 1000, config=engine.GameConfig(players=8).to_dict()
        )
        self.assertIsNone(protocol.validate_organizer_message(msg))
        self.assertIsNotNone(protocol.parse_line('{"x":NaN}')[1])
        self.assertFalse(protocol.is_checkpoint_ok({"x": float("inf")}))


class ScheduleTests(unittest.TestCase):
    def test_hundred_teams(self):
        teams = [f"team-{i}" for i in range(100)]
        first = build_schedule(teams, 100, 42)
        second = build_schedule(teams, 100, 43)
        audit = audit_schedule(first, teams, 100)
        self.assertEqual(len(first), 2500)
        self.assertGreaterEqual(min(audit["unique_opponents"].values()), 90)
        self.assertNotEqual([g.seats for g in first], [g.seats for g in second])
        self.assertEqual(first, build_schedule(teams, 100, 42))
        self.assertEqual(len({g.seed for g in first}), 2500)

    def test_feasible_nondivisible_rosters_and_quotas(self):
        for players in range(4, 9):
            for count in (players, players + 1, 2 * players + 1):
                teams = [str(i) for i in range(count)]
                for seed in (1, 13, 78):
                    audit_schedule(
                        build_schedule(teams, players * 2, seed, players),
                        teams,
                        players * 2,
                        players,
                    )
        with self.assertRaises(ValueError):
            build_schedule([str(i) for i in range(5)], 3)
        audit_schedule(
            build_schedule([str(i) for i in range(8)], 3, 1),
            [str(i) for i in range(8)],
            3,
        )


class AllocationTests(unittest.TestCase):
    def test_cleanup_failure_quarantines_allocation(self):
        pool = ResourcePool(4, 16 * 1024**3, 4 * 1024**3)
        item = ImageSubmission(IMAGE, "sha256:local", ResourceLimits())
        with (
            patch("triad_bluff.match_worker.docker_available", return_value=True),
            patch(
                "triad_bluff.match_worker.run_commands",
                side_effect=CleanupError("uncertain cleanup"),
            ),
            self.assertRaises(CleanupError),
        ):
            run_docker_match({s: item for s in range(4)}, resource_pool=pool)
        self.assertEqual(pool.used[0], 4)
        self.assertIsNone(pool.acquire([ResourceLimits()]))

    def test_atomic_resource_exclusion(self):
        pool = ResourcePool(
            8, 32 * 1024**3, 8 * 1024**3, {"GPU-A": 16 * 1024**3, "GPU-B": 8 * 1024**3}
        )
        req = ResourceLimits(gpu_bytes=1024**3)
        first = pool.acquire([req, req])
        self.assertEqual(len(set(first[1])), 2)
        self.assertIsNone(pool.acquire([req]))
        pool.release(first[0])
        second = pool.acquire([req])
        pool.release(second[0])
        self.assertEqual(pool.used, [0.0, 0, 0])
        with self.assertRaises(ValueError):
            pool.acquire([ResourceLimits(cpu=100)])

    def test_docker_names_devices_and_digest(self):
        with self.assertRaises(ValueError):
            resolve_backend("unknown")
        a = docker_run_command(IMAGE, 0, ResourceLimits())
        b = docker_run_command(IMAGE, 0, ResourceLimits())
        self.assertNotEqual(a[a.index("--name") + 1], b[b.index("--name") + 1])
        self.assertIn("--interactive", a)
        self.assertIn("--pull=never", a)
        self.assertNotIn("--gpus", a)
        self.assertIn("NVIDIA_VISIBLE_DEVICES=void", a)
        gpu = docker_run_command(IMAGE, 1, ResourceLimits(), True, "GPU-A")
        self.assertEqual(gpu[gpu.index("--gpus") + 1], "device=GPU-A")
        for bad in ("team:latest", "image", "team@sha256:abc"):
            with self.assertRaises(ValueError):
                docker_run_command(bad, 0, ResourceLimits())
        with self.assertRaises(ValueError):
            docker_run_command(IMAGE, 0, ResourceLimits(), True)

    def test_image_labels_inspection(self):
        labels = {
            "org.triad-bluff." + k: v
            for k, v in {
                "protocol": "1.0",
                "runtime": "2",
                "cpu": "1",
                "ram-bytes": "1073741824",
                "scratch-bytes": "1073741824",
                "gpu": "false",
                "gpu-bytes": "0",
            }.items()
        }
        data = {
            "Size": 1000,
            "Os": "linux",
            "Architecture": "amd64",
            "RepoDigests": [IMAGE],
            "Id": "sha256:local",
            "Config": {
                "Entrypoint": ["python", "src/agent.py"],
                "User": "10000:10000",
                "Labels": labels,
            },
        }
        with patch(
            "triad_bluff.submissions.subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, json.dumps([data])),
        ), patch("triad_bluff.limits.uncompressed_image_size", return_value=1000):
            self.assertEqual(inspect_image(IMAGE).limits.cpu, 1)
            labels["org.triad-bluff.cpu"] = "nan"
            with (
                patch(
                    "triad_bluff.submissions.subprocess.run",
                    return_value=subprocess.CompletedProcess([], 0, json.dumps([data])),
                ),
                self.assertRaises(ValueError),
            ):
                inspect_image(IMAGE)


class TransportTests(unittest.TestCase):
    def test_match_deadline_completes_with_fallbacks(self):
        commands = {
            s: [sys.executable, "-c", "import time; time.sleep(30)"] for s in range(4)
        }
        result = run_commands(
            commands,
            5,
            engine.GameConfig(2),
            timeout=0.1,
            init_timeout=0.1,
            match_timeout=0.05,
        )
        self.assertTrue(any(f["reason"] == "match_deadline" for f in result.faults))
        self.assertIsNotNone(result.state.outcome)
        self.assertGreater(sum(result.fallbacks.values()), 0)

    def test_restart_preserves_accepted_checkpoint(self):
        code = """import json, sys
calls = 0
for line in sys.stdin:
    m = json.loads(line)
    if m['type'] == 'initialize':
        print(json.dumps({'type':'ready','request_id':m['request_id'],'agent_state':{'counter':0}}),flush=True)
    elif m['type'] == 'act':
        calls += 1
        if calls == 2: raise SystemExit(1)
        counter = m['agent_state']['counter']
        with open(sys.argv[1], 'a') as log: log.write(str(counter)+'\\n')
        o=m['observation']
        c=o['hand'][0]
        a={'type':'accept'} if o['phase']=='CHALLENGE' else {'type':'place','card_refs':[c['card_ref']],'claimed_rank':c['rank']}
        print(json.dumps({'type':'action','request_id':m['request_id'],'action':a,'agent_state':{'counter':counter+1}}),flush=True)
    else:
        print(json.dumps({'type':'done','request_id':m['request_id']}),flush=True)
        break
"""
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "checkpoints.txt")
            commands = {0: [sys.executable, "-c", code, path]}
            commands.update({s: [sys.executable, str(SDK_AGENT)] for s in range(1, 4)})
            result = run_commands(
                commands, 7, engine.GameConfig(5), max_restarts=2, match_timeout=10
            )
            self.assertEqual(Path(path).read_text().splitlines(), ["0", "1", "2"])
            self.assertGreater(result.fallbacks[0], 0)

    def test_container_cleanup_is_explicit_and_failure_propagates(self):
        def process():
            item = AgentProcess.__new__(AgentProcess)
            item.closed = False
            item.command = ["docker", "run", "--name", "unique-attempt", IMAGE]
            item.proc = MagicMock()
            item.proc.poll.return_value = 0
            return item

        with patch(
            "triad_bluff.local_runner.subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, b"", b""),
        ) as remove:
            process().close()
            self.assertEqual(
                remove.call_args.args[0], ["docker", "rm", "-f", "unique-attempt"]
            )
        with patch(
            "triad_bluff.local_runner.subprocess.run",
            side_effect=[
                subprocess.CompletedProcess(
                    [],
                    1,
                    b"",
                    b"removal of container unique-attempt is already in progress",
                ),
                subprocess.CompletedProcess(
                    [], 1, b"", b"No such container: unique-attempt"
                ),
            ],
        ) as remove:
            process().close()
            self.assertEqual(remove.call_count, 2)
        with (
            patch(
                "triad_bluff.local_runner.subprocess.run",
                return_value=subprocess.CompletedProcess(
                    [],
                    1,
                    b"",
                    b"removal of container unique-attempt is already in progress",
                ),
            ),
            patch("triad_bluff.local_runner.time.monotonic", side_effect=[0, 0, 0, 11]),
            patch("triad_bluff.local_runner.time.sleep"),
            self.assertRaises(InfrastructureError),
        ):
            process().close()
        with (
            patch(
                "triad_bluff.local_runner.subprocess.run",
                return_value=subprocess.CompletedProcess(
                    [], 1, b"", b"daemon unavailable"
                ),
            ),
            self.assertRaises(InfrastructureError),
        ):
            process().close()

    def test_missing_transport_is_infrastructure_failure(self):
        commands = {s: ["missing-executable-bluff-test"] for s in range(4)}
        with self.assertRaises(InfrastructureError):
            run_commands(commands, 1, engine.GameConfig(2), match_timeout=2)

    def test_nonreader_write_timeout(self):
        process = AgentProcess([sys.executable, "-c", "import time; time.sleep(30)"])
        started = time.monotonic()
        try:
            with self.assertRaises(TimeoutError):
                process.request({"data": "x" * 1024**2}, 0.15)
        finally:
            process.close()
        self.assertLess(time.monotonic() - started, 3)

    def test_output_flood_and_large_unterminated_line(self):
        for code in (
            "import os; os.write(1,b'{}\\n'*10000)",
            "import os; os.write(1,b'x'*5000000)",
        ):
            process = AgentProcess([sys.executable, "-c", code], stdout_limit=1024**2)
            try:
                deadline = time.monotonic() + 3
                while process.failure is None and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertIsNotNone(process.failure)
                self.assertLessEqual(process.queue.qsize(), 2)
            finally:
                process.close()

    def test_crash_fallback_and_restart_budget(self):
        commands = {s: [sys.executable, "-c", "raise SystemExit(1)"] for s in range(4)}
        result = run_commands(
            commands,
            7,
            engine.GameConfig(3),
            timeout=0.2,
            init_timeout=0.2,
            max_restarts=1,
            match_timeout=5,
        )
        self.assertIsNotNone(result.state.outcome)
        self.assertGreater(sum(result.fallbacks.values()), 0)
        self.assertLessEqual(len(result.faults), 8)

    def test_valid_sdk_six_player_two_deck_match(self):
        commands = {s: [sys.executable, str(SDK_AGENT)] for s in range(6)}
        result = run_commands(
            commands, 123, engine.GameConfig(players=6, decks=2), match_timeout=20
        )
        self.assertEqual(result.faults, [])
        self.assertEqual(sum(result.fallbacks.values()), 0)
        self.assertEqual(len(result.state.outcome.placements), 6)


class EventTests(unittest.TestCase):
    def test_preflight_lifecycle_with_actual_sdk_process(self):
        item = ImageSubmission(IMAGE, "sha256:local", ResourceLimits())
        pool = ResourcePool(4, 16 * 1024**3, 4 * 1024**3)
        with patch(
            "triad_bluff.event.docker_run_command",
            return_value=[sys.executable, str(SDK_AGENT)],
        ):
            preflight(item, engine.GameConfig(players=6, decks=2), pool)
        self.assertEqual(pool.used, [0.0, 0, 0])

    @unittest.skipUnless(
        docker_available() and os.environ.get("BLUFF_TEST_IMAGE"),
        "Docker/compliant integration image unavailable",
    )
    def test_real_docker_image_lifecycle(self):
        item = inspect_image(os.environ["BLUFF_TEST_IMAGE"])
        pool = ResourcePool(4, 16 * 1024**3, 4 * 1024**3)
        preflight(item, engine.GameConfig(), pool)

    def test_scoreboard_ties_have_no_fabricated_winner(self):
        record = {"points": {"A": 2.75, "B": 2.75}, "winner": None, "fallbacks": {}}
        rows = scoreboard([record], ["A", "B"])
        self.assertEqual([r["rank"] for r in rows], [1, 2])
        self.assertEqual([r["wins"] for r in rows], [0, 0])

    def test_event_persistence_resume_and_config_freeze(self):
        manifest = {
            "teams": [{"team": str(i), "image": IMAGE} for i in range(8)],
            "appearances": 4,
            "workers": 2,
            "schedule_seed": 12,
            "game": {"max_turns": 20},
            "host": {"cpu": 8, "ram_bytes": 32 * 1024**3, "scratch_bytes": 8 * 1024**3},
        }
        item = ImageSubmission(IMAGE, "sha256:local", ResourceLimits())

        def fake_match(images, seed, config, *args, **kwargs):
            result = run_game(
                seed, [TruthfulAgent() for _ in range(config.players)], config
            )
            return type(
                "Result",
                (),
                {
                    "state": result.state,
                    "faults": result.faults,
                    "fallbacks": result.fallbacks,
                    "latencies": {s: [] for s in range(config.players)},
                },
            )()

        with (
            tempfile.TemporaryDirectory() as directory,
            patch("triad_bluff.event.docker_available", return_value=True),
            patch("triad_bluff.submissions.docker_available", return_value=True),
            patch("triad_bluff.event.inspect_image", return_value=item),
            patch("triad_bluff.event.preflight"),
            patch(
                "triad_bluff.match_worker.run_docker_match", side_effect=fake_match
            ) as matches,
        ):
            first = run_event(manifest, directory)
            self.assertEqual(matches.call_count, 8)
            self.assertTrue(all(r["games"] == 4 for r in first))
            self.assertEqual(first, run_event(manifest, directory))
            self.assertEqual(matches.call_count, 8)
            accepted = Path(directory) / "results/000000.json"
            original = accepted.read_bytes()
            tampered = json.loads(original)
            team = next(iter(tampered["points"]))
            tampered["points"][team] += 100
            accepted.write_text(json.dumps(tampered))
            with self.assertRaisesRegex(ValueError, "differs from its frozen trace"):
                run_event(manifest, directory)
            accepted.write_bytes(original)
            manifest["appearances"] = 8
            with self.assertRaises(ValueError):
                run_event(manifest, directory)


class ExistingCoreTests(unittest.TestCase):
    def test_existing_engine_protocol_and_sdk_assertions(self):
        # Run existing dependency-free pytest-style functions without needing pytest.
        for filename in ("test_engine.py", "test_protocol.py", "test_scheduler.py"):
            spec = importlib.util.spec_from_file_location(
                filename, ENGINE_ROOT / "tests" / filename
            )
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            for name in sorted(vars(module)):
                if name.startswith("test_"):
                    getattr(module, name)()


if __name__ == "__main__":
    unittest.main()
