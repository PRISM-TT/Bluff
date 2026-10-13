# Reusing agent executions

`Worker.run()` keeps one table of agent processes per executor thread for the
batch. Healthy subprocesses and Docker containers receive `game_over` / `done`,
then a new `initialize` for the next game. Each game starts with fresh checkpoints,
fault counts, latency samples, and output accounting. Request IDs remain unique
throughout a pool's lifetime, including when callers repeat a game ID.

For Docker games, the pool holds its CPU/RAM/scratch/GPU resource lease until its
containers have been removed. The same roster can rotate seats without starting
new containers. A different roster or resource configuration recycles the table.
Idle tables may be reclaimed when another game needs their reserved resources.
The number of warm tables never exceeds worker concurrency.

Crashes and protocol faults replace the affected execution. Cleanup failures
quarantine the resource reservation and prevent the pool from starting more
executions. Exhausting the iterator, closing it early, or raising an exception
closes the batch's warm pools after in-flight executor work has stopped.

The SDK's Python and TypeScript adapters now wait for another `initialize` after
sending `done`; stdin EOF ends the process. Rebuild participant images from the
updated SDK to retain loaded models between games. Existing images that exit after
`done` remain compatible but necessarily require a replacement process/container.
Game hooks must reset game-specific state on every initialize while retaining
only reusable data such as loaded model weights.

Direct `run_match` / `run_docker_match` calls remain single-game executions unless
passed an explicitly owned `PersistentAgentPool`. Its caller must invoke `close()`
after the final game. Do not share a pool between concurrently running games.

On macOS/Linux, request writes use nonblocking pipes and a deadline instead of
creating a writer thread for every decision. Windows retains the threaded writer
fallback.
