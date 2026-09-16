from __future__ import annotations

import json

from triad_bluff import engine, protocol


def test_parse_line_rejects_duplicate_keys_per_object_only():
    message, error = protocol.parse_line('{"type":"act","observation":{"type":"nested"}}')
    assert error is None and message["observation"]["type"] == "nested"
    assert protocol.parse_line('{"type":1,"type":2}')[1] == "duplicate json key"


def test_observation_shape_and_privacy_check():
    state = engine.new_game(seed=1)
    observation = engine.observe(state, 0)
    assert protocol.check_observation_shape(observation) is None
    leaked = json.loads(json.dumps(observation))
    leaked["seed"] = 1
    assert protocol.check_observation_shape(leaked) == "observation leaks hidden state"


def test_structured_response_validation():
    assert protocol.validate_agent_response({"type":"action","request_id":"r","action":{"type":"accept"}}, "action", "r") is None
    assert protocol.validate_agent_response({"type":"action","request_id":"r"}, "action", "r") == "action must be an object"
