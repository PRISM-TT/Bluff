"""Standalone truthful Bluff protocol agent for subprocess tests."""

import json
import sys

for line in sys.stdin:
    message = json.loads(line)
    kind = message["type"]
    response = {"request_id": message["request_id"]}
    if kind == "initialize":
        response["type"] = "ready"
    elif kind == "act":
        obs = message["observation"]
        response["type"] = "action"
        if obs["phase"] == "CHALLENGE":
            response["action"] = {"type": "accept"}
        else:
            card = obs["hand"][0]
            response["action"] = {
                "type": "place",
                "card_refs": [card["card_ref"]],
                "claimed_rank": card["rank"],
            }
    else:
        response["type"] = "done"
    print(json.dumps(response), flush=True)
    if kind == "game_over":
        break
