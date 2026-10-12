"""Regenerate local SDK contracts and provenance from the organizer contract."""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE_ROOT = ROOT / "Bluff" if (ROOT / "Bluff" / "src").is_dir() else ROOT
SOURCE = ENGINE_ROOT / "src/triad_bluff"
SDK_ROOT = (
    ROOT / "bluffSDK"
    if (ROOT / "bluffSDK/src/agent.py").is_file()
    else ROOT.parent / "bluffSDK"
)
AGENTS_ROOT = ROOT.parent / "BluffSDK-agents/agents"
BENCHMARK_ROOT = (
    ROOT / "bluffEngine"
    if (ROOT / "bluffEngine/src/benchmark_agent.py").is_file()
    else ROOT.parent / "bluffEngine"
)


def sha(path):
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    protocol = (
        (SOURCE / "protocol.py")
        .read_text(encoding="utf-8-sig")
        .replace(
            "from .engine import PROTOCOL_VERSION, RULESET_VERSION",
            'PROTOCOL_VERSION = "1.0"\nRULESET_VERSION = "triad-bluff-v1"',
        )
    )
    config_schema = {
        "type": "object",
        "required": ["max_turns"],
        "properties": {
            "max_turns": {"type": "integer", "minimum": 1, "maximum": 10000},
            "players": {"type": "integer", "minimum": 4, "maximum": 8},
            "decks": {"type": "integer", "minimum": 1, "maximum": 8},
            "max_batch": {"const": 4},
            "position_points": {
                "type": "array",
                "minItems": 4,
                "maxItems": 8,
                "items": {"type": "number", "minimum": 0},
            },
        },
        "additionalProperties": False,
    }
    schemas = {}
    for path in sorted((SOURCE / "schemas").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8-sig"))

        def visit(item):
            if isinstance(item, dict):
                if item.get("maximum") == 3:
                    item["maximum"] = 7
                if item.get("minItems") == 4 and item.get("maxItems") == 4:
                    item["maxItems"] = 8
                for value in item.values():
                    visit(value)
            elif isinstance(item, list):
                for value in item:
                    visit(value)

        visit(data)
        if path.stem == "initialize":
            data["properties"]["config"] = config_schema
        if path.stem == "observation":
            data["properties"]["game_config"] = config_schema
        path.write_text(
            json.dumps(data, separators=(",", ":")) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        schemas[path.name] = path.read_bytes()
    for target in (
        SDK_ROOT / "src/bluff_agent",
        AGENTS_ROOT / "bluff-agent/src/bluff_agent",
        BENCHMARK_ROOT / "src/bluff_benchmark",
        AGENTS_ROOT / "bluff-baselines/src/bluff_agent",
        AGENTS_ROOT / "bluff-ml-agent/src/bluff_agent",
    ):
        (target / "protocol.py").write_text(protocol, encoding="utf-8", newline="\n")
        if target.name == "bluff_benchmark":
            (target / "adapter.py").write_bytes(
                (SDK_ROOT / "src/bluff_agent/adapter.py").read_bytes()
            )
        (target / "schemas").mkdir(exist_ok=True)
        for name, content in schemas.items():
            (target / "schemas" / name).write_bytes(content)
        vendor = {
            "source_revision": "event-runtime-v2",
            "source": "Bluff/src/triad_bluff",
            "game": "triad-bluff-v1",
            "protocol_sha256": sha(target / "protocol.py"),
            "schema_sha256": {
                Path(name).stem: sha(target / "schemas" / name) for name in schemas
            },
        }
        (target / "schemas/VENDOR.json").write_text(
            json.dumps(vendor, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        (target / "VENDOR.json").write_text(
            json.dumps(vendor, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
    ts = SDK_ROOT / "templates/typescript/src"
    for name, content in schemas.items():
        (ts / "schemas" / name).write_bytes(content)
    vendor = {
        "source_revision": "event-runtime-v2",
        "source": "Bluff/src/triad_bluff",
        "game": "triad-bluff-v1",
        "protocol_sha256": sha(ts / "protocol.ts"),
        "schema_sha256": {
            Path(name).stem: sha(ts / "schemas" / name) for name in schemas
        },
    }
    (ts / "VENDOR.json").write_text(
        json.dumps(vendor, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print("Python and TypeScript contract copies regenerated")


if __name__ == "__main__":
    main()
