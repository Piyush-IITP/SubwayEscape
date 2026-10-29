# Running and reviewing the bot

The submission is the single standard-library Python file `submission/my_bot.py`.
Python 3.8+ works with its syntax; local checks used Python 3.13. The PDF reader
used for the audit is not a bot dependency. No network or disk access is performed
by the bot, and all decisions are autonomous.

From the repository root:

```powershell
python tools/check_bot.py --team-info submission/team_info.json
python -m unittest discover -s tests -v
python practice_arena/run_practice.py --bot "{python} submission/my_bot.py" --bot "{python} sample_bot/python/basic_bot.py" --runs 10 --log-dir benchmarks/logs/manual
```

From inside `submission/`, the launch command is `python my_bot.py`, already set
in `team_info.json`. Team name, organizer-issued ID and participant identities
remain placeholders: enter your real registration details before handing it in.
Do not submit the local PDF tooling, tests or benchmark logs.

## Components

* `Topology`: static adjacency, base-weight all-pairs Dijkstra and hop distances
  on maps up to 200 nodes; lazy per-source preprocessing above that size. Spatial
  cells accelerate node hazard lookups. IDs need not be dense or start at zero.
* `Tracker`: consecutive observations, velocity-prediction error, observed carried
  leakage and detection of positions inconsistent with the node-only protocol.
  Unknown mid-edge states HOLD because the kit supplies no edge-progress contract.
* `Forecast`: linear police forecasts refreshed every turn. Current legality comes
  from input edge weights. Future segment blocking and endpoint risk are estimates.
* `Router`: current backward multi-source safehouse Dijkstra, then backward
  spacetime dynamic programming for bank/collect targets with explicit HOLD edges.
  Service actions consume one tick. Routes include survival scores and their first
  action. The multi-source map also advances loaded runners when the forecast
  horizon cannot cover the complete return trip.
* `Bot.plan`: exact observed TTL, capacity and remaining action count; direct bank
  comparison; single-drop and two-drop tours; Hungarian primary assignments and
  conflict repair for secondary chain reservations. Co-located drops share one
  node reservation. Each COLLECT models the first drop, then replans next turn.
* Tactical gate: rejects immediate capture or a destination with no next-turn
  escape. DEPOSIT is exempt because it banks before capture in the practice engine.
* `validate`: independent legality/duplicate-collection checks before serialization.
* `Budget`: 210 ms cooperative deadline, leaving approximately 40 ms of the desired
  250 ms target for finishing validation and output. A legal bank/escape/HOLD
  fallback is prepared first. Unknown code/input errors are caught at the stream
  boundary. Each input line gets one flushed JSON output, including malformed lines.

## Parameters and limits

Defaults selected from the tuning sweep: forecast horizon **16**, risk-cost weight
**3**, depth-2 chains enabled. Up to 12 candidate nodes per runner, capped at 24
globally. Complete collection tours must fit the forecast horizon as well as the
match deadline. This bounds runtime, but can miss profitable long tours on very
large official maps. Loaded runners still use the current safehouse map beyond
the horizon. Re-run tuning with a longer horizon if official map sizes require it.

The risk score is heuristic, not a calibrated probability. Police may change
hidden goals. A future blocked edge can therefore invalidate a previously safe
plan, which is why actions are replanned from fresh observations every tick.
Future forecasts include a speed-based margin capped at 2.5 units; the normalized
edge-weight risk penalty is .12. Current input edge legality is unchanged.

The carried-decay prior is .01 until a quiet observed balance transition identifies
a rate. Zero is a valid estimate. Once positive carried decay is observed, new
drops use their own leak rates as carry priors, and collection blends rates by
capacity-limited value. With zero/unknown carried decay, the existing collection
reset/relearn policy is retained because the unconditional change regressed scores.
Empty bags/deposits clear stale rates. No per-item decay data or official carried
formula is supplied by the kit. See `../benchmarks/review/REVIEW.md` for the tested
alternatives and tradeoffs; the opponent-discount candidate was not retained.

The total-bank-value/time objective discourages low-return detours even when the
practice engine has no carrying decay. A pickup on the current node is evaluated
against banking in exactly the same assignment matrix, so it only interrupts a
return trip if its expected value and action efficiency justify it.

No bot can guarantee zero captures, zero endgame inventory or zero OS-induced
timeouts on arbitrary unknown maps. The benchmark report gives measured results,
including simultaneous opponent-collection failures, rather than claiming those
events are impossible.

## Reproduce benchmarking

```powershell
# Parameter sweep: 3 training maps, each with both seat orders, 5 configurations
python tools/benchmark_bot.py --sweep --seed 1 --runs 3 --output benchmarks/tuning.json
# Actual JSON pipes: 10 unseen maps, both seat orders (20 matches)
python tools/benchmark_bot.py --process --seed 101 --runs 10 --output benchmarks/holdout_process.json
# Independent maps with no opponent, isolating legality and endgame handling
python tools/benchmark_bot.py --solo --seed 201 --runs 5 --output benchmarks/solo.json
```

The benchmark script calls the repository's unchanged `PracticeArena.step`.
In-process mode removes IPC overhead for tuning; process mode launches the actual
submission file. Both retain the simulator's shared drops, fixed action order,
police, TTL and capture checks. Results include all match records, deposits,
captures, endgame loot, latency and invalid-action events. `stunned_ticks` counts
post-step observations marked STUNNED, not necessarily the number of commands
ignored. The official engine remains unavailable, so these are practice results.
