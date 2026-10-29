# Improvement review — 2026-10-29

The proposals were checked against the engine, tested as candidates, and compared
against the previous submission on the same seeds. Architecture, horizon 16,
risk weight 3, and the **210 ms** cooperative budget remain unchanged.

## Decisions

| Proposal | Decision | Evidence |
|---|---|---|
| Always apply each ground drop's lambda to carried cash | **Conditional** | The practice engine never decays carried cash. Per-drop priors now activate only after a quiet observation proves positive carried decay. Otherwise the previous tuned practice policy is preserved. |
| Preserve/blend the carried rate after collection | **Conditional** | In observed carried-decay mode, initialize/blend by available capacity and bag value; clear on empty bag/deposit and undo a provisional blend if the requested drop remains. Unconditionally preserving zero through pickups regressed practice scores. |
| Select the most valuable drop at a node | **Reject** | `_apply_action` takes the first matching drop. COLLECT has no drop ID selector. Pricing a later, better drop as immediately collectable is incorrect. A regression test covers this case. |
| Speed-based forecast margin and .12 edge penalty | **Keep** | Same-seed ablation improved mean deposited cash and removed the avoidable solo capture. Current received edge legality remains authoritative. |
| Infer opponents and apply a .80 discount | **Reject for submission** | Implemented and tested with three-tick expiry, TTL/own-collection exclusions and one-hop proximity. The full candidate reduced rejected COLLECTs but lowered banked cash. Removing the discount improved the candidate on the ablation seeds. |

The retained decay branch treats a drop's lambda as a **prior**, not a discovered
official carry formula. The exact hidden-engine composition remains unavailable.
For no/unknown carried decay, collection still clears the estimate as before; this
is a deliberate departure from the requested unconditional reset removal, justified
by the measured regression. The .01 planning prior is a heuristic in that mode.

Opponent sightings from missing drops are uncertain: they are retrospective, do
not reveal where an opponent will move next, and may also reflect unknown cleanup
rules in the official engine. Fewer rejected actions alone is not the objective.

## Capture investigation

See `captures_before.json` and the reproducible `tools/trace_captures.py`.

* **Seed 204, tick 0:** runner at node 16 is 8.026 units from an officer with radius
  15. All four incident edges are already blocked. Every legal action leaves the
  runner in the capture circle. This capture is unavoidable; no forecast can make
  the requested five-map capture total zero under the supplied engine.
* **Seed 205, tick 121:** the old bot reaches safehouse 21, banks at tick 120, and
  is captured empty-handed next tick after all exits close. The officer's velocity
  remains approximately (1.571, .103) throughout the preceding observations.
  This is not a patrol turn at a junction. The retained safety changes avoid this
  capture on the replay, but do not establish a universal survival guarantee.

## Experiments

Competitive sets use seeds **101-110 in both seats** (20 matches), and solo
sets use **201-205** (five matches). These seeds have now been used to select
changes; they are regression sets, **not fresh held-out evidence** for this review.

| Version | Competitive mean cash | Wins | Solo mean cash | Solo captures, total |
|---|---:|---:|---:|---:|
| Previous submission | 19,364.66 | 18/20 | 18,426.02 | 2 |
| Combined candidate: adaptive per-drop priors, safety, opponent discount | 18,670.94 | 16/20 | 17,402.01 | 1 |
| Revised decay candidate + safety, discount disabled | 19,122.18 | 18/20 | 17,402.01 | 1 |
| Safety-only full ablation | 19,525.38 | 17/20 | 18,607.62 | 1 |
| **Final submission** | **19,525.38** | **17/20** | **18,607.62** | **1** |

The final policy raises mean competitive cash by **0.83%** and solo cash by
**0.99%**, while reducing the solo capture total to its unavoidable minimum.
The tradeoff is explicit: win count is lower, and competitive rejected COLLECTs
rise from **1.65 to 1.90 per match**. The opponent's mean score also changes because
the two bots share drops. The new paired margin is 2,648.87 versus 2,659.08
previously, so this is a small improvement in the specified banked-cash objective,
not proof of better win probability or a statistically established general gain.

`ablations.json` isolates decay, decay+safety, and safety-only on seeds 101/102
(both seats) and solo seeds 201/205. `safety_only_full.json` extends the retained
safety change to all requested maps. Candidate source snapshots and raw results
are preserved for audit; none belong in the competition submission.

The final submission also includes the conditional positive-carry-decay branch,
empty-bag rate cleanup, and validation before recording actions. These produce
the same practice score trajectories as the safety-only version. Final verification
is in `holdout_final.json` (real subprocesses) and `solo_final.json` (in-process),
with hashes of the final source.

Final competitive latency: **20.02 ms average**, **104.80 ms maximum including
startup**. Zero captures, final unbanked cash, missed replies and disqualifications
in that 20-match set. The 38 rejected actions were COLLECT races, verified against
the recorded drop-presence events. Solo latency: **20.47 ms average**, **80.51 ms
maximum**; zero rejected actions, unbanked cash, misses or disqualifications.
Subprocess watchdog fallback counts are unknown/null; actual reply times were
all below 250 ms. No arbitrary-input or OS scheduling runtime guarantee is claimed.

## Correctness and reproduction

The **33-test** suite and all six repository protocol scenarios pass. Tests cover
the retained capacity-weighted rate blend, initializing from an empty bag after
carried decay is established, restoring a blend after failed collection, separate
post-pickup lambdas, first-drop semantics, and current versus future edge legality.
The rejected candidate's tests also passed before selection; their source is
archived as `candidate_tests_snapshot.txt`, outside the active suite.

```powershell
python tests/test_bot.py
python tools/check_bot.py --team-info submission/team_info.json
python tools/benchmark_bot.py --solo --seed 201 --runs 5 --output benchmarks/review/solo_final.json
python tools/benchmark_bot.py --process --seed 101 --runs 10 --output benchmarks/review/holdout_final.json
python tools/review_variants.py --output benchmarks/review/ablations_replay.json
python tools/trace_captures.py --output benchmarks/review/captures_replay.json
```

`review_variants.py` uses the archived combined candidate by default, so its
settings remain reproducible after the final source changes. No external Python
packages are required. Run commands from the repository root.
