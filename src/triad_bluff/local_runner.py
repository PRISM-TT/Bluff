"""Local subprocess runner for the same protocol used in evaluation."""

from __future__ import annotations

import queue
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Any

from . import engine, protocol


@dataclass
class RunnerResult:
    state: engine.GameState
    fallbacks: dict[int, int]
    faults: list[dict[str, Any]]
    latencies: dict[int, list[float]]


class AgentProcess:
    def __init__(self, command: list[str], cwd: str | None = None) -> None:
        self.proc = subprocess.Popen(command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, bufsize=1)
        self.queue: queue.Queue[str | None] = queue.Queue()
        self.stderr_bytes = 0
        self.stderr_data = bytearray()
        self.stderr_truncated = False
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _read(self) -> None:
        assert self.proc.stdout is not None
        try:
            for line in self.proc.stdout:
                self.queue.put(line)
        finally:
            self.queue.put(None)

    def _read_stderr(self) -> None:
        stream = self.proc.stderr
        if stream is None:
            return
        while True:
            block = stream.read(4096)
            if not block:
                return
            encoded = block.encode("utf-8", errors="replace")
            self.stderr_bytes += len(encoded)
            remaining = protocol.MAX_STDERR_PER_GAME - len(self.stderr_data)
            if remaining > 0:
                self.stderr_data.extend(encoded[:remaining])
            if len(encoded) > remaining:
                self.stderr_truncated = True

    def send(self, message: dict[str, Any]) -> None:
        if self.proc.stdin is None:
            raise RuntimeError("agent stdin unavailable")
        self.proc.stdin.write(protocol.dumps_line(message) + "\n")
        self.proc.stdin.flush()

    def receive(self, timeout: float) -> dict[str, Any]:
        try:
            line = self.queue.get(timeout=timeout)
        except queue.Empty as exc:
            raise TimeoutError("agent response deadline exceeded") from exc
        if line is None:
            raise RuntimeError("agent exited without a response")
        value, error = protocol.parse_line(line)
        if error or not isinstance(value, dict):
            raise ValueError(error or "response is not an object")
        return value

    def close(self) -> None:
        if self.proc.stdin is not None:
            self.proc.stdin.close()
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        else:
            self.proc.wait()

    def diagnostics(self) -> dict[str, Any]:
        return {"stderr_bytes": self.stderr_bytes, "stderr_truncated": self.stderr_truncated}


def run_commands(commands: dict[int, list[str]], seed: int = 0,
                 config: engine.GameConfig | None = None, timeout: float = 5.0,
                 init_timeout: float = 60.0, game_id: str = "match") -> RunnerResult:
    state = engine.new_game(config, seed)
    processes: dict[int, AgentProcess] = {}
    checkpoints: dict[int, Any] = {seat: None for seat in range(4)}
    fallbacks = {seat: 0 for seat in range(4)}
    faults: list[dict[str, Any]] = []
    latencies = {seat: [] for seat in range(4)}
    counter = 0
    try:
        for seat, command in commands.items():
            agent = AgentProcess(command)
            processes[seat] = agent
            request_id = protocol.make_request_id(game_id, counter)
            counter += 1
            agent.send(protocol.build_initialize(game_id, seat, request_id, state.config.max_turns))
            response = agent.receive(init_timeout)
            error = protocol.validate_agent_response(response, "ready", request_id)
            if error:
                raise RuntimeError(f"seat {seat} initialization failed: {error}")
            checkpoints[seat] = response.get("agent_state")
        while state.outcome is None:
            decision = engine.next_decision(state)
            assert decision is not None
            request_id = protocol.make_request_id(game_id, counter)
            counter += 1
            process = processes[decision.seat]
            process.send(protocol.build_act(game_id, request_id, engine.observe(state, decision.seat), checkpoints[decision.seat]))
            started = time.monotonic()
            try:
                response = process.receive(timeout)
                latencies[decision.seat].append(time.monotonic() - started)
                error = protocol.validate_agent_response(response, "action", request_id)
                if error:
                    raise ValueError(error)
                action = engine.decode_action(state, decision, response["action"])
                transition = engine.step(state, decision, action)
                if not transition.ok:
                    raise ValueError(transition.error or "engine rejected action")
                if response.get("agent_state") is not None:
                    checkpoints[decision.seat] = response["agent_state"]
            except Exception as exc:
                fallback = engine.fallback_action(state, decision)
                if fallback is None:
                    raise
                fallbacks[decision.seat] += 1
                faults.append({"seat": decision.seat, "phase": decision.phase, "reason": type(exc).__name__, **process.diagnostics()})
                # A faulting session is discarded. Respawn it before its next
                # decision; the accepted checkpoint is reintroduced via act.
                process.close()
                replacement: AgentProcess | None = None
                try:
                    replacement = AgentProcess(commands[decision.seat])
                    processes[decision.seat] = replacement
                    restart_id = protocol.make_request_id(game_id, counter)
                    counter += 1
                    replacement.send(protocol.build_initialize(game_id, decision.seat, restart_id, state.config.max_turns))
                    ready = replacement.receive(init_timeout)
                    restart_error = protocol.validate_agent_response(ready, "ready", restart_id)
                    if restart_error:
                        raise RuntimeError(restart_error)
                    checkpoints[decision.seat] = ready.get("agent_state") if ready.get("agent_state") is not None else checkpoints[decision.seat]
                except (OSError, RuntimeError, TimeoutError, TypeError, ValueError) as restart_exc:
                    diagnostics = replacement.diagnostics() if replacement is not None else process.diagnostics()
                    faults.append({"seat": decision.seat, "phase": decision.phase, "reason": "restart:" + type(restart_exc).__name__, **diagnostics})
                transition = engine.step(state, decision, fallback)
                if not transition.ok:
                    raise RuntimeError(f"fallback rejected: {transition.error}") from exc
        for seat, process in processes.items():
            request_id = protocol.make_request_id(game_id, counter)
            counter += 1
            process.send(protocol.build_game_over(game_id, request_id, state.outcome.to_dict(), engine.observe(state, seat)))
            try:
                response = process.receive(timeout)
                error = protocol.validate_agent_response(response, "done", request_id)
                if error:
                    faults.append({"seat": seat, "phase": "FINISHED", "reason": error, **process.diagnostics()})
            except (OSError, RuntimeError, TimeoutError, TypeError, ValueError) as exc:
                faults.append({"seat": seat, "phase": "FINISHED", "reason": type(exc).__name__, **process.diagnostics()})
    finally:
        for process in processes.values():
            process.close()
    return RunnerResult(state, fallbacks, faults, latencies)
