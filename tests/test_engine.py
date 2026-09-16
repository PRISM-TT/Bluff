from __future__ import annotations

from triad_bluff import engine
from triad_bluff.baselines import TruthfulAgent
from triad_bluff.cards import RANKS, build_canonical_deck
from triad_bluff.simulator import run_game


def place_action(state: engine.GameState, rank: str | None = None, count: int = 1) -> engine.EngineAction:
    decision = engine.next_decision(state)
    assert decision is not None and decision.phase == engine.PLACE
    hand = engine.observe(state, decision.seat)["hand"]
    selected = hand[:count]
    return engine.EngineAction("place", tuple(card["card_ref"] for card in selected), rank or selected[0]["rank"])


def finish_challenge(state: engine.GameState, choice: str = "accept") -> None:
    while state.phase == engine.CHALLENGE:
        decision = engine.next_decision(state)
        assert decision is not None
        transition = engine.step(state, decision, engine.EngineAction(choice))
        assert transition.ok, transition.error


def test_deck_and_deal_conservation():
    assert len(build_canonical_deck()) == 52
    assert len({card.uid for card in build_canonical_deck()}) == 52
    state = engine.new_game(seed=4)
    assert [len(hand) for hand in state.hands] == [13, 13, 13, 13]
    assert engine.total_cards(state) == 52


def test_observation_uses_deterministic_local_references_and_no_uids():
    state = engine.new_game(seed=5)
    observation = engine.observe(state, state.current_seat)
    assert observation["placing_seat"] == state.current_seat
    assert [card["card_ref"] for card in observation["hand"]] == [f"h{i}" for i in range(13)]
    assert all(set(card) == {"card_ref", "rank", "suit"} for card in observation["hand"])
    assert '"uid"' not in str(observation)
    assert '"seed"' not in str(observation)


def test_invalid_action_does_not_mutate_state():
    state = engine.new_game(seed=6)
    decision = engine.next_decision(state)
    assert decision is not None
    before = engine.state_snapshot_key(state)
    bad = engine.decode_action
    try:
        bad(state, decision, {"type": "place", "card_refs": ["h0", "h0"], "claimed_rank": "A"})
    except ValueError:
        pass
    assert engine.state_snapshot_key(state) == before


def test_claim_window_is_sealed_until_all_choices_arrive():
    state = engine.new_game(seed=9)
    decision = engine.next_decision(state)
    assert decision is not None
    transition = engine.step(state, decision, place_action(state, count=2))
    assert transition.ok and state.phase == engine.CHALLENGE
    assert len(state.challenge_priority) == 3
    first = engine.next_decision(state)
    assert first is not None
    assert engine.step(state, first, engine.EngineAction("challenge")).ok
    assert state.phase == engine.CHALLENGE
    assert state.pending_claim is not None
    assert all("choice" not in event for event in state.public_history)


def test_truthful_challenge_makes_challenger_pick_up_whole_pile():
    state = engine.new_game(seed=10)
    decision = engine.next_decision(state)
    assert decision is not None
    placer = decision.seat
    # Find a pair of same-rank cards in the current hand and place them truthfully.
    observation = engine.observe(state, placer)
    rank = next(card["rank"] for card in observation["hand"] if sum(c["rank"] == card["rank"] for c in observation["hand"]) >= 2)
    refs = [card["card_ref"] for card in observation["hand"] if card["rank"] == rank][:2]
    assert engine.step(state, decision, engine.EngineAction("place", tuple(refs), rank)).ok
    initial_pile = len(state.pile)
    challenger = state.challenge_priority[0]
    while state.phase == engine.CHALLENGE:
        current = engine.next_decision(state)
        assert current is not None
        choice = "challenge" if current.seat == challenger else "accept"
        assert engine.step(state, current, engine.EngineAction(choice)).ok
    assert state.pile == []
    assert len(state.hands[challenger]) >= 13 + initial_pile
    resolved = [event for event in state.public_history if event["type"] == "challenge_resolved"][-1]
    assert resolved["truthful"] is True
    assert len(resolved["revealed_batch"]) == 2


def test_lie_challenge_makes_placer_pick_up_and_does_not_finish():
    state = engine.new_game(seed=11)
    decision = engine.next_decision(state)
    assert decision is not None
    observation = engine.observe(state, decision.seat)
    ranks = {card["rank"] for card in observation["hand"]}
    rank = next(rank for rank in RANKS if rank not in ranks)
    refs = [observation["hand"][0]["card_ref"]]
    assert engine.step(state, decision, engine.EngineAction("place", tuple(refs), rank)).ok
    challenger = state.challenge_priority[0]
    while state.phase == engine.CHALLENGE:
        current = engine.next_decision(state)
        assert current is not None
        choice = "challenge" if current.seat == challenger else "accept"
        assert engine.step(state, current, engine.EngineAction(choice)).ok
    assert len(state.hands[decision.seat]) > 0
    assert decision.seat not in state.finished_set


def test_fallback_is_deterministic_and_legal():
    state = engine.new_game(seed=12)
    decision = engine.next_decision(state)
    assert decision is not None
    fallback = engine.fallback_action(state, decision)
    assert fallback is not None
    assert engine.step(state, decision, fallback).ok
    while state.phase == engine.CHALLENGE:
        d = engine.next_decision(state)
        assert d is not None
        assert engine.step(state, d, engine.fallback_action(state, d)).ok


def test_full_truthful_game_terminates_with_four_places():
    result = run_game(13, [TruthfulAgent() for _ in range(4)], engine.GameConfig(300))
    assert result.outcome.reason == "all_placed"
    assert result.outcome.placements and len(result.outcome.placements) == 4
    assert sum(result.outcome.points.values()) == 11.0
    assert engine.total_cards(result.state) == 52


def test_cap_preserves_confirmed_finish_points():
    result = run_game(14, [TruthfulAgent() for _ in range(4)], engine.GameConfig(1))
    assert result.outcome.reason == "turn_limit_partial"
    assert sum(result.outcome.points.values()) == 11.0
