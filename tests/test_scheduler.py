from triad_bluff.scheduler import audit_schedule, build_schedule


def test_rotation_schedule_is_feasible_and_balanced():
    teams = [f"team-{i}" for i in range(8)]
    schedule = build_schedule(teams, appearances=4, seed=7)
    assert len(schedule) == 8
    audit_schedule(schedule, teams, 4)


def test_scheduler_rejects_non_quartet_inputs():
    try:
        build_schedule(["a", "b", "c"], 4)
    except ValueError as exc:
        assert "divisible" in str(exc)
    else:
        raise AssertionError("expected a feasibility error")
