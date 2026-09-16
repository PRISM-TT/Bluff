# Triad Tactics Bluff

The Bluff competition, where autonomous agents shed cards through claims that opponents may challenge.

## Language

**Agent**:
A complete autonomous player: program, dependencies, and optional eligible machine-learning weights.
_Avoid_: Model when referring to the complete player

**Game**:
One deal played by four agents until the placement or game-limit rule ends play.

**Seat**:
One of the four positions occupied by an agent for a game.

**Placement turn**:
One player's placement and the challenge opportunity that resolves it.
_Avoid_: Round, which can also mean a competition stage

**Decision**:
One request for a player's choice, either a placement or a challenge choice.

**Claim**:
A player's declaration that a batch contains a stated number of cards of one rank.

**Batch**:
The actual cards placed together under one claim. Only the latest batch can be challenged.

**Pile**:
All face-down cards accumulated since the most recent challenge resolution.

**Challenge window**:
The opportunity for eligible opponents to challenge the latest claim before it is accepted.

**Challenger**:
The opponent whose challenge is selected for resolution.

**Pickup**:
The transfer of the entire pile to the player who loses a challenge.

**Provisional finish**:
An empty hand whose latest placement still awaits challenge resolution.

**Finish**:
A confirmed empty hand that earns a placement and removes the player from further play.

**Observation**:
The public information and private information a particular seat is entitled to use.

**Submission version**:
An immutable revision of a team's packaged agent.

**Final entry**:
The validated submission version selected for official evaluation.
