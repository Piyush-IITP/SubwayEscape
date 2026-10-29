# Subway Escape: implementation strategy and evidence

Latest scoped implementation: `submission/my_bot.py` is canonical; `Coder.py`
imports it as a compatibility entry point. The low-risk roadmap upgrades and
zero/global/per-drop decay verification are recorded in `benchmarks/roi/REPORT.md`.

Ground truth inspected on 2026-10-28; improvement review on 2026-10-29. The original supplied blueprint is preserved
in `docs/original_master_strategy.md`. The official statement was read from
`C:/Users/Piyush Kumar/Downloads/AIhack.pdf` (two pages).

## Evidence boundary

**The official engine is not in this repository.** `README.md` and the arena's
module docstring explicitly say the simulator is an approximation. Exact formulas
below describe `practice_arena/practice_arena.py`, not the hidden judge. The PDF
mentions carried leakage, cleanup floors and mid-edge HOLD; the supplied protocol
and simulator do not implement these mechanics. No official FAQ file accompanies
the kit, so the blueprint's FAQ claims cannot be independently verified here.

## Repository inventory

* `README.md`, `docs/01..05`: rules, protocol, running, testing and references.
* `templates/{python,cpp}/my_bot.*`: protocol wrappers with HOLD strategies.
* `sample_bot/{python,cpp}/basic_bot.*`: equivalent greedy collectors; current-weight
  Dijkstra, 80% capacity return threshold, no decay/TTL/police prediction.
* `practice_arena/practice_arena.py`: the only simulator; all configuration is
  inline. `run_practice.py` runs shared-map matches and reports statistics.
* `tools/check_bot.py`: six synthetic protocol checks; accepts arbitrary process
  commands. `build_cpp.{bat,sh}`: C++17 build helpers.
* `third_party/json.hpp`: bundled nlohmann JSON 3.11.3, infrastructure, not rules.
* `submission/team_info.json`: placeholder identities and Python launch command.
* The pre-existing untracked `submission/my_bot.py` was the unchanged HOLD template;
  saved to `docs/original_submission_template.py` before replacement.
* Existing practice logs are empty; bytecode is generated, not authoritative source.
* No separate map/config files, official engine, Java starter, STRATEGY.md or PDF
  existed inside the clone. The supplied Downloads documents were used instead.

## Exact protocol

Persistent process; one JSON line on stdin and one flushed JSON line on stdout per
tick. Tick numbers are **0..299**, not 1..300. No extra output on stdout.

```
{
  "tick": int,
  "graph_nodes": [{"id": int, "x": number, "y": number,
                   "type": "junction"|"money_spot"|"safehouse"}],
  "graph_edges": [{"from": int, "to": int, "base_weight": number,
                   "current_weight": number}],
  "my_runners": [{"id": int, "current_node": int, "x": number, "y": number,
                  "carrying_loot": number, "max_capacity": number,
                  "status": "ACTIVE"|"STUNNED", "stun_ticks_remaining": int}],
  "active_money_drops": [{"drop_id": int, "node_id": int,
     "target_safehouse_node": int, "current_value": number,
     "leak_lambda": number, "ttl_remaining": int}],
  "police_officers": [{"id": int, "x": number, "y": number,
                       "vx": number, "vy": number, "radius": number}]
}
```

Edges are undirected and appear once. Negative `current_weight` means blocked.
Output is `{"runner_actions":[{"runner_id":int,"action":ACTION,...}]}`;
`ACTION` is HOLD/COLLECT/DEPOSIT/TRAVERSE. Only TRAVERSE requires `target_node`,
an adjacent node with an open edge. Unknown extra fields are unnecessary.
There is no enemy state, edge progress, target edge, carried item list, decay rate,
police destination, map boundary, score, horizon or floor field.

## Exact practice mechanics

### Movement, weights and collision

`_apply_action`: an open TRAVERSE teleports to its neighboring endpoint in **one
action tick**, regardless of weight. There is no interpolated motion, reversal or
mid-edge HOLD. `base_weight = hypot(b.x-a.x,b.y-a.y)` affects no movement duration.

Let `q=clamp(dot(p-a,b-a)/|b-a|^2,0,1)` (q=0 for a zero-length edge), and
`d=min_p |p-(a+q(b-a))|`. `_update_edge_weights` implements:

```
d <= 15: blocked (internally infinity; serialized as -1.0)
otherwise c=max(0,1-(d-15)/45)
current_weight=base_weight+60*c*c
```

The block threshold uses the global radius constant 15, whereas capture uses each
officer's `radius`. Endpoint capture is `hypot(r.x-p.x,r.y-p.y) <= p.radius` after
all actions. No swept collision test occurs during a hop. A clear endpoint alone
does not make a blocked crossing legal; always obey received edge weights.

Capture resets stun to 3 and loot to 0, even if already stunned. A newly recorded
capture increments the capture counter only if not already stunned. Counters are
decremented before actions: a single isolated capture at t suppresses actions at
t+1 and t+2; the runner is active again at t+3. Continued overlap extends the stun.
DEPOSIT occurs before capture, so cash deposited that tick is already safe.

### Cash

`_drop_value = base_value * exp(-leak*(tick-spawn_tick))`. The input already contains
this decayed value; do not decay it from spawn time again. TTL is decremented after
actions; TTL=1 is collectable now. Arrival after a travel time a is feasible iff
`a < ttl_remaining`. Drops are removed only at TTL<=0: **no value cleanup floor**.
There is **no carried decay** anywhere in the practice arena.

COLLECT selects the first matching drop in the internal list, adds
`min(capacity-loot, value)`, and removes the **entire** drop, discarding overflow.
It does not collect every drop on that node. Normal spawning allows one per spot,
but robust planning must reserve nodes and account for one action per drop.
DEPOSIT banks all loot at any node of type safehouse, ignoring target_safehouse_node.

### Police and tick order

Police travel in free 2D space toward hidden random goals, without boundary bounces.
If distance to goal < 1.5*speed, choose a fresh uniform goal in [20,480]^2. Then
`v=speed*(goal-pos)/distance` and `pos += v`; speed is uniform in [1.5,3.5].
Future motion is exactly linear only until the next hidden goal switch. Neither
goals nor RNG state are exposed. Claiming exact long-term prediction is unjustified.

Order: move police -> recompute weights -> decrement stun -> send observations ->
read all replies -> apply actions in bot insertion order -> capture -> TTL cleanup ->
possibly spawn -> tick++. Thus action t is checked against **observed p(t)**,
not p(t+1); prediction at t+1 is for the following action and escape viability.

### Map, competition and timing

60 random nodes, minimum separation 22, 4 safehouses, 10 money spots, 6 police;
connect three nearest neighbors and bridge components. Up to 8 drops, value
U[150,750], leak U[.004,.02], TTL integer [35,80]. Initially fill spots up to cap;
after each tick spawn at most one with probability .6. Runner capacity 500.
One runner per bot in practice; shared drops are awarded to the first bot whose
COLLECT is processed. Other bot positions are not observable. Friendly runners
can be coordinated in general protocol inputs, but the stock arena cannot test
multiple runners owned by one bot.

1 second per reply, **3 seconds total on tick 0** (1+2 startup grace), three
consecutive misses disqualify. Process exit can disqualify immediately. Illegal
game actions increment BadActs but are not protocol misses. Only the first matching
action for each runner is used. A missed reply leaves the runner stationary.

Python 3.8+ and C++17 are supplied/recommended; Python standard library suffices.
Any executable supporting JSON lines can run, including Java, but no Java wrapper
is included. Memory limit 256 MB is in PDF; this practice subprocess harness does
not enforce a memory limit.

## Corrected optimization model

Use **action ticks**, not weight sums, for decay, TTL and deadline calculations.
Weights remain authoritative for immediate legality and useful as soft risk cues.
For actions at offsets 0..T-1, depositing at T-1 is legal iff `T <= 300-tick`.

At pickup offset a, available cash is `M*exp(-lambda_d*a)` and actual pickup is
limited by remaining capacity. Carried decay is estimated per runner from quiet,
consecutive observations after HOLD/TRAVERSE, excluding captures and stun. Until
observed, use a conservative .01 prior. A value of exactly zero is valid evidence
of the practice arena's no-decay rule. Mixed-rate inventory cannot be identified
exactly from an aggregate balance. After positive carried decay is observed,
new pickups use their own ground lambdas as carry priors and the tracker blends
rates by bag value and capacity-limited pickup value. Empty bags/deposits clear
the rate. In zero/unknown-decay mode, retain the original collection reset/relearn
policy: unconditional per-drop priors and preserving zero through every pickup
regressed measured practice scores. See `benchmarks/review/REVIEW.md`.

The implementation now uses the explicit experimental after-actions ordering:
existing cash has `total_actions-1` carried decay applications before banking,
and a lot collected at offset `a` has `total_actions-1-a`. DEPOSIT itself removes
cash before leakage. The original blueprint's additional deposit decay was a
conservative convention, not an extracted official formula. The hidden ordering
still needs confirmation. With measured lambda_c=0 both conventions coincide.
Evaluate full existing bag decay,
capacity-limited additions and survival on both legs for each tour. Compare direct
banking with single-drop and depth-2 tours. Positive marginal value is necessary
for detours, but **not sufficient**: with lambda_c=0 it would otherwise justify
arbitrarily long tiny detours. Also compare banked value per total action tick
against immediate banking's rate (an opportunity-cost penalty).

Predict positions linearly and refresh every tick; track velocity innovations.
For future offsets add `min(2.5, .35*speed*min(t,2))` to the edge clearance
radius and node-risk uncertainty; received current weights still determine
immediate legality. The normalized edge-inflation penalty is now .12, up from .02.
Use endpoint danger and projected segment blocking, with rising uncertainty over
the forecast. Survival numbers are heuristic risk scores, not calibrated capture
probabilities. Do not embed the practice quadratic inflation formula or hidden
random goals in the submitted bot.

Precompute topology, base-weight shortest paths, hop shortest paths and spatial
cells. Each turn build spacetime hazards, a backward multi-source Dijkstra safehouse
map and time-indexed routing tables with HOLD transitions. Replan every tick;
two-step escape viability avoids entering nodes about to become surrounded.
Hungarian matching assigns distinct drop **nodes** plus private bank/idle columns;
reserve a chain's second node too, resolving overlapping chain reservations before
emitting actions. No unseen opponent positions are invented.

At endgame, prune any tour that cannot deposit before the final action and force
banking when profitable alternatives cannot fit. Pickup tours longer than four
actions reserve one extra tick; shorter tours can use all remaining actions.
Safehouse and near-endgame location locks were removed so immediate banking
competes with feasible pickup plans. Capacity is projected at pickup time. This
minimizes stranded cash; zero stranded cash cannot be guaranteed if police block
all exits, stun a loaded runner, or the hidden engine differs.

Use a cooperative monotonic watchdog, reserve time for validation/serialization,
and prepare legal fallback actions before expensive search. A complete validated
single-drop Hungarian assignment becomes the incumbent before depth-2 search;
chain or conflict-repair timeouts preserve it. Python cannot promise
a hard wall-clock bound under OS pauses or unbounded input size; benchmark actual
latency and avoid claiming absolute zero-crash/zero-timeout guarantees.

## Official-engine questions still unresolved

Official multi-tick progress schema and kinematics; actual edge inflation;
patrol goal rule; carry leak composition/order; cleanup floor; collection order
for coincident drops; capture timing; official startup grace. The PDF alone cannot
answer them. Until supplied, unsupported mid-edge observations should trigger a
safe HOLD rather than fabricated movement fields.

## Implemented bot and measured results

The entries below describe the earlier reviewed source. See
`benchmarks/roi/REPORT.md` for the newest implementation and both decay modes.

Current review: `benchmarks/review/REVIEW.md`. The retained changes raise mean
competitive cash to 19,525.38 and solo cash to 18,607.62, but wins change from
18/20 to 17/20. Solo captures fall from two to one; the remaining seed-204 capture
is unavoidable at tick 0. There are 33 passing tests. The earlier figures below
are historical results for the original source, preserved for comparison.

`submission/my_bot.py` implements the components above as a standalone Python
submission. The selected forecast horizon is 16 ticks with risk-cost weight 3;
chains remain enabled. Candidates are bounded to 12 per runner and 24 globally.
The per-turn cooperative deadline is 210 ms. See `docs/BOT_GUIDE.md` for component
details, launch instructions, candidate limits and adaptation caveats.

On 20 held-out subprocess matches (10 maps, both seat orders), the bot won 18,
averaging 19,364.66 banked cash versus 16,705.58 for the supplied baseline (+15.92%).
It had zero captures, zero final carried cash, zero missed replies and a maximum
response of 122.83 ms. There were 33 same-tick opponent COLLECT races across the
20 matches. Five separate solo maps had two captures total, demonstrating that
the predictor does not guarantee survival. The 26-test suite passes.

Full raw results, tuning/ablation details, timing caveats and limitations are in
`benchmarks/REPORT.md`. The holdout was evaluated after choosing hyperparameters;
results from the practice arena should not be extrapolated to the hidden judge.
