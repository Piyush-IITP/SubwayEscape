# Subway Escape: roadmap for a stronger official-engine bot

Prepared 2026-10-29. **This is an implementation plan, not a new bot or a claim of measured improvement.** Only this Markdown file was added for this task.

The working assumption is your statement that the official engine changes the practice game by adding cash decay. If the organizers have confirmed that, keep the other mechanics unchanged and concentrate effort on the decay rule. Still establish exactly **which cash decays, at what rate, and at which point in the tick**: those details can change the best action.

No algorithm can guarantee beating every unknown opponent on every map. Some starts are unavoidable captures, and opponents can use equally strong methods. The realistic goal is to improve total banked cash across representative official-like games, keep weak-case performance acceptable, and preserve the 210 ms computation budget.

**My strongest recommendation:** build a faithful decay test environment, fix the small planning exclusions below, then add inventory-aware planning across multiple deposits. That has a clearer justification than adding a neural network, a huge search tree, or more hand-tuned risk penalties.

## 1. What is already implemented, and what is actually missing

The current source is [submission/Coder.py](submission/Coder.py). Its content hash at inspection was:

```
eaa2525e975e1c95e4b8f1b464d464961ac6b93ee3389670449d75d12b04d844
```

It already contains topology preprocessing, police prediction, spacetime routing with HOLD, multi-source safehouse routing, depth-2 drop chains, Hungarian assignment, tactical checks, and a 210 ms watchdog. Adding those algorithms again would not be an upgrade.

The useful gaps are more specific:

| Current behavior | Why it can lose value | Proposed change |
|---|---|---|
| One observation of positive carried decay enables per-drop carry priors | Positive decay does not identify the composition rule | Compare a few plausible transition models and track confidence |
| One effective lambda represents an existing bag | Mixed lots generally do not follow one fixed exponential | Keep confirmed inventory lots when the engine supports itemwise decay |
| Every loaded runner on a safehouse immediately deposits | A tiny deposit can cost a valuable expiring pickup | Compare deposit with other feasible plans instead of always locking |
| `rem <= td + 2` forbids every pickup | Some profitable pickups fit comfortably before tick 300 | Prune by actual service/deposit timing and route uncertainty |
| Full now means no collection tour is considered | Decay can create capacity before a later pickup | Check capacity at the pickup event |
| A complete pickup-and-bank trip must fit `H=16` | A profitable 17-tick trip is rejected even early in the match | Separate economic planning horizon from police forecast horizon |
| One fixed risk-weighted route is retained | Different bags prefer different time/risk tradeoffs | Keep a few route alternatives and price them with actual decay |
| Tour scoring stops at the first deposit | It ignores the next earning opportunity and post-deposit traps | Add continuation value or explicitly plan another deposit cycle |
| Timeout returns the original fallback | A completed better plan can be discarded | Preserve the best fully valid plan throughout search |
| Hungarian assigns primary drops, then repairs chain conflicts | A runner's second-best chain may be best for the whole team | Select among complete tours when multiple friendly runners exist |

### A prerequisite unrelated to strategy: align the filename

At inspection, `submission/Coder.py` exists, but `submission/team_info.json` still names `my_bot.py`. The test suite and benchmark helper also still import/reference `my_bot.py`. This mismatch needs fixing before a future implementation is tested or submitted.

Choose one canonical filename. If keeping `Coder.py`, update the entry file, launch command, test imports, subprocess paths, and benchmark source-hash path consistently. Alternatively restore the original filename consistently. Do not maintain two independently edited copies.

The existing generic runner can already be pointed directly at the actual file:

```powershell
python tools/check_bot.py --bot "{python} submission/Coder.py"
python practice_arena/run_practice.py --bot "{python} submission/Coder.py" --bot "{python} sample_bot/python/basic_bot.py" --runs 10
```

These commands are instructions for later; no matches or tests were run for this roadmap. The specialized `tools/benchmark_bot.py` still needs its filename references aligned first.

## 2. Implementation priorities

Priority here reflects reasoning and implementation cost, **not an experimentally measured ranking**.

| Order | Work | Expected benefit | Difficulty | Keep only if |
|---|---|---|---|---|
| 0 | Filename alignment and decay-enabled simulator variants | Makes all subsequent evidence meaningful | Low–medium | Protocol and hand-calculated engine cases pass |
| 1 | Correct decay exposure counts; relax unjustified deposit/endgame/full-bag exclusions | Stops rejecting demonstrably profitable actions | Low–medium | Counterexamples improve without endgame regressions |
| 2 | Preserve a complete incumbent under the watchdog | Makes extra search useful and safer | Medium | Forced interruption always returns the best completed valid response |
| 3 | Identify carry model and confirm lot acquisitions | Accurate value and capacity forecasts | Medium | Forecast errors improve on unseen transitions |
| 4 | Several route profiles and an economic horizon beyond 16 ticks | Finds choices the current router cannot express | Medium | Gains survive different decay rates and blocked tails |
| 5 | Event-based beam search across intermediate deposits | Optimizes actual banked money across several actions | Medium–high | Beats current depth-2 policy after runtime costs |
| 6 | Post-deposit opportunity and escape value | Improves the runner's next earning cycle | Medium | Helps early/midgame and vanishes appropriately at the end |
| 7 | Complete-tour team assignment | Avoids sacrificing good chains during conflict repair | Medium | Official matches actually have multiple friendly runners |
| 8 | Calibrated patrol scenarios and opponent race probabilities | Handles uncertainty more intelligently | High | Improves cash, not just cosmetic capture/action counts |

If you have time for only three experiments, do orders **0, 1 and 5**, adding the minimum inventory and anytime infrastructure needed by the search. A correct objective and model usually matter more than a fashionable algorithm name.

## 3. Build a test environment that actually leaks carried cash

The existing `practice_arena/practice_arena.py` has no carried decay. Our historical benchmarks therefore do not evaluate most of the bot's positive-carry-decay behavior. A change that loses on that arena may still help a confirmed decay engine, and the reverse is also true.

Create a separate experimental arena adapter or subclass. Preserve the reference arena so you can always reproduce the original game. Start with the organizers' precise rule if available. Otherwise test these explicitly labeled hypotheses:

| Model | Carried-balance transition | What must be established |
|---|---|---|
| No carried decay | `I_next = I` on a quiet tick | Compatibility baseline |
| Global carry rate | `I_next = I * exp(-lambda_global)` | Whether the global rate is supplied, constant or inferred |
| Independent lots | `q_i_next = q_i * exp(-lambda_i)` | Whether a collected drop keeps its own lambda |
| Fixed blended rate after collection | Blend the bag rate at pickup, then decay the aggregate | Distinct from independent lots; do not silently substitute it |

For each relevant model, test whether decay happens before or after actions, whether new pickups decay on the collection tick, and whether deposited cash is removed before that tick's leakage. Model ground decay and TTL separately. If the only confirmed change is carried decay, do not also invent new movement physics or police rules.

Useful development rates are `0`, `.005`, `.02`, and `.05` per tick, with heterogeneous per-drop rates. These are **test values**, not official constants. Include rounding in a separate robustness profile rather than assuming it exists.

Record a money-accounting breakdown: actual received cash, ground expiry, overflow discarded, carried decay, capture loss, banked cash and final carried cash. Under a modeled engine, these flows should reconcile. This reveals whether a policy improves by reducing leakage, taking better drops or merely changing the opponent's supply.

### Important benchmark detail

The practice engine uses a shared RNG for several processes. Changing collections can change spawning and subsequent RNG consumption, so the same initial seed does not ensure identical future police/drop trajectories under different bots.

Keep stock-arena comparisons, but consider a second controlled development harness with separate RNG streams or exogenous random tapes for police, spawning and opponents. Preserve legal spawn eligibility and distribution; do not force money onto occupied spots. Label this as a modified experimental harness, not the official engine. Neither the seed nor future random draws should be visible to the bot.

## 4. Get decay timing right before changing heuristics

Travel time, action count and the number of decay applications are not automatically identical.

For an **illustrative after-actions decay rule** in which DEPOSIT removes the bag before decay:

| Action sequence | Number of carry decays before banking |
|---|---:|
| DEPOSIT now | 0 |
| TRAVERSE, DEPOSIT | 1 |
| COLLECT, TRAVERSE, DEPOSIT | 2 after collection |

The current planner uses action counts that include the final DEPOSIT inside some decay exponents. Under this illustrative ordering, that charges an extra decay. Under another official ordering, the correction may differ. Fix the transition model, not an exponent by guesswork.

Use this representation in simulations:

\[
V_i = q_i\exp(-\lambda_i E_i),
\]

where `E_i` is the actual number of carried-decay applications experienced by lot `i` before banking. Maintain a separate action clock for TTL, police movement and tick 300. The received `current_value` is already ground-decayed; do not decay it from spawn time again.

**Acceptance tests:** immediate deposit, collect-and-deposit on the same node in two separate actions, collect/move/deposit, TTL=1, partial pickup, and deposit on the very last action. Work out the expected cash by hand for every supported timing model.

## 5. The key mathematical insight: pickup does not necessarily protect cash

Ignoring discrete boundary corrections for this derivation, let:

- `M` be a drop's currently observed value;
- `p` be elapsed time until pickup;
- `D` be elapsed time until deposit;
- `lambda_g` and `lambda_c` be its ground and carried rates.

Then:

\[
V = M e^{-\lambda_g p} e^{-\lambda_c(D-p)}
  = M e^{-\lambda_c D}e^{-(\lambda_g-\lambda_c)p}.
\]

If `lambda_g == lambda_c`, this reduces to:

\[
\boxed{V = M e^{-\lambda D}}.
\]

**For a fixed deposit time, pickup timing cancels.** Picking up earlier does not stop leakage. For example, with `M=300`, `lambda=.02` and deposit at time 10, pickup at time 2 or time 7 both yield approximately **245.62**, under this timing convention.

That does not mean pickup timing is irrelevant in the game: TTL, capacity, contention, capture and service-action constraints still matter. It means a bot that prioritizes “collect the fastest-leaking drop first” can optimize the wrong event. Often it should prioritize **banking a batch earlier**.

The more general rule is useful too:

- `lambda_g > lambda_c`: collecting earlier preserves value relative to leaving it on the ground.
- `lambda_g < lambda_c`: later collection can preserve value, provided the drop remains available and the plan still works.
- Equal rates: choose pickup timing based on route/service feasibility, TTL, risk and contention; choose deposit timing to preserve value.

This is a derivation for the stated model, not a claim about an unobserved official rate-composition rule.

## 6. Use confirmed inventory lots when the engine decays lots independently

**Current limitation:** `Tracker` stores one effective lambda per runner. A weighted average rate is an instantaneous approximation; it is generally not an exact forecast for a heterogeneous bag.

For confirmed current lots `(q_i, lambda_i)`, forecast:

\[
I(h) = \sum_i q_i e^{-\lambda_i h}.
\]

If the initial weighted rate is `lambda_bar`, convexity gives:

\[
I(h) \ge I(0)e^{-\bar\lambda h},\qquad h\ge0.
\]

A bag with 100 units at rate 0 and 100 units at rate .1 retains **136.79** after ten decay applications. The frozen weighted rate .05 predicts only **121.31**. Those are illustrative values; the discrepancy can change whether a detour is worthwhile.

The exact instantaneous effective rate is:

\[
\lambda_{eff}(h)=\frac{\sum_i\lambda_i q_i e^{-\lambda_i h}}{I(h)},
\qquad
\frac{d\lambda_{eff}}{dh}=-\operatorname{Var}_h(\lambda)\le0.
\]

Fast-leaking components disappear faster, so the surviving mixture becomes less leaky. A permanent blended rate misses that effect.

### Implementable design

1. Add a small `InventoryModel` inside or alongside `Tracker`, with aggregate and lot-based alternatives.
2. Store **pending** pickup information when emitting COLLECT; confirm the received amount from the next observed balance using the timing model.
3. A vanished drop alone does not prove our collection succeeded: an opponent may have collected it. The current `pending_rates` rollback only detects one failure case, where the drop remains visible.
4. Limit confirmed received value by actual capacity at the collection event. Account for discarded overflow.
5. Clear lots on confirmed deposit/capture; reconcile their sum to observations within rounding tolerance.
6. Cache `exp(-lambda*h)` for relevant short horizons; merge identical-rate lots. Any rate bucketing needs an explicit error bound.

Do not run a lot model merely because positive carried decay exists. Compare a small family of candidate transition models against natural quiet observations. For example, update model weights with normalized squared prediction errors and a rounding floor. Fit the global-rate candidate separately. Require repeated evidence, and retain uncertainty when models are indistinguishable.

The current global, sticky `carry_decay_observed` boolean cannot identify these models. One tiny balance decrease should not silently select an itemwise model for all runners. Use per-runner evidence where rates may differ. Learn while making useful moves; do not deliberately hold a valuable bag in danger just to estimate lambda.

**Acceptance tests:** heterogeneous lots, an actual global-rate engine, rounding, nonconsecutive observations, failed contested collection, full/partial capacity, capture and deposit. Compare one- to twenty-tick balance predictions, not just the inferred lambda.

## 7. Cheap planning fixes before a larger search algorithm

These are concrete exclusions in `Bot.plan`, not speculative new machinery.

### A. Replace unconditional safehouse banking with a comparison

The current `lock` always deposits when a loaded runner is on a safehouse.

Counterexample: carry 1 unit at a safehouse, with a 400-unit drop one hop away and TTL=2. With sufficient remaining time and moderate decay:

- DEPOSIT now, TRAVERSE next, COLLECT later misses the drop's lifetime.
- TRAVERSE, COLLECT, TRAVERSE, DEPOSIT can bank nearly the entire 401-unit total.

Keep immediate banking as a strong candidate, but allow a feasible alternative to beat it. Do not replace the rule with “always leave a safehouse”; use the complete decay/capacity/risk calculation.

### B. Replace the fixed endgame lock with actual feasibility

The current `rem <= td+2` lock rejects every detour.

Counterexample: four actions remain; the runner carries 1 unit, stands on a 400-unit drop, and is one hop from a safehouse. Direct banking takes two actions. COLLECT, TRAVERSE, DEPOSIT takes three and is feasible on a clear deterministic route, but the current lock suppresses it.

Require that the simulated final deposit fits before the deadline. Add a buffer only for an uncertain route tail or credible stun/delay risk; do not spend two imaginary safety ticks on every clearly feasible local action. On the last action, banking accessible cash remains the priority.

### C. Evaluate future capacity at the pickup event

The current `cap > bag` condition excludes tours when a runner is full now. Under carried decay, a preceding movement may create room before a later pickup. Compute available capacity after the correctly counted decay applications.

This does **not** authorize COLLECT with a full bag right now if the engine checks capacity before decay. That action may discard a drop for zero received value.

### D. Keep first-drop semantics

If several drops share a node and COLLECT still takes the first one, represent them as a queue of separate collection events. Never price the best later drop as though it could be selected immediately. A deeper search can evaluate paying the first collection action to reach the second drop, if useful and feasible.

**Acceptance:** encode the counterexamples as tiny deterministic tests, then run them with nonzero leakage. Keep the all-runner validator and hard tick-300 condition.

## 8. Plan several pickup and deposit events, not just a longer pickup chain

### The value of a detour

For current lots `q_i`, direct-bank exposure `b` and an additional delay `delta`, the cash bleed caused by the delay is:

\[
L(\delta)=\sum_i q_i e^{-\lambda_i b}(1-e^{-\lambda_i\delta}).
\]

A detour must cover this loss, any additional risk, and the earning opportunities it displaces. For 400 units with rate .02, delaying an otherwise immediate deposit by three decay applications costs **23.29** before any capture risk. With zero decay, time still has value because the runner could start another trip.

### Why the current `expected_cash / total_ticks` is incomplete

A per-trip rate is useful, but the game maximizes banked cash over a finite match. A 20-unit bank in two ticks need not dominate a 90-unit bank in ten ticks if no other profitable trip fits afterward. Equally, a slightly smaller first bank may leave the runner beside the next valuable drop.

Use the finite-horizon form:

\[
V(s,R)=\max_a \mathbb E[r_{bank}(s,a)+V(s',R-\Delta(a))],
\qquad V(s,0)=0.
\]

Unbanked terminal inventory contributes zero. Credit deposited cash exactly once and remove it from inventory. Only sum rewards available before the deadline.

### Practical algorithm: event-based beam search

Preserve the present depth-2 policy as a cheap incumbent. Search over macro-events:

- travel to a candidate drop and COLLECT;
- travel to any safehouse and DEPOSIT;
- a short purposeful HOLD that changes route safety or timing.

Each search state records node, elapsed actions, remaining drop IDs/collection queues, confirmed or simulated inventory, banked reward, first action, and uncertainty/risk information. Expand approximately 3–4 pickups and up to 2 deposits at first. Crucially compare:

```
collect A -> collect B -> deposit
collect A -> deposit -> collect B -> deposit
deposit existing bag -> collect A -> deposit
skip a tiny immediate deposit -> rescue an expiring drop -> deposit
```

Start with roughly 8–12 useful targets and a beam of 16–32 states. These are initial experimental settings, not proven optimal or guaranteed to fit 210 ms. Replan from new observations every tick and execute only the first action.

Every promising partial state should have a **complete deposit continuation** evaluated. Rank unfinished states with a terminal estimate, but do not claim its carried cash is already banked. For an optimistic search bound, you may ignore competition/risk and reduce travel constraints; do not use that bound as the executable plan's value.

Dominance pruning must respect node, time, remaining drops, future waiting safety and inventory composition. More current cash is not automatically better when it occupies capacity with fast-leaking lots. Begin with conservative duplicate-state elimination rather than a mathematically invalid dominance rule.

Rolling-horizon search with a terminal value is a standard design pattern; the specific event states and economic model above are proposals for this bot. [Warren Powell's overview of direct lookahead and value-function methods](https://warrenpowell.org/computational-stochastic-optimization/).

**Acceptance:** compare against exhaustive action enumeration on tiny graphs with two or three drops and short horizons; then against the current bot on fresh maps. Require benefit from intermediate deposits separately from the benefit of just searching more pickups.

## 9. Improve routing without replacing the entire router

### A. Keep multiple time/risk alternatives

The current `Router.table` selects one route using a fixed cost approximately equal to `ticks + 3*(-log(survival)) + edge penalties`. `Bot.plan` only sees the selected route, so it cannot choose another path that better suits a fast-leaking bag.

For one homogeneous bag and a calibrated route survival probability, let `E(P)` count the carried-decay applications before banking along route `P`:

\[
\text{bank value}=I P_{survive}e^{-\lambda E(P)},
\]

so route choice minimizes:

\[
\lambda E(P)-\log P_{survive}.
\]

A fast route beats a slower route when:

\[
\frac{P_{fast}}{P_{slow}}>e^{-\lambda(E_{slow}-E_{fast})}.
\]

For mixed lots, evaluate `P_survive * sum_i(q_i * exp(-lambda_i*E(P)))` for the bag already carried. Keep action duration separate for deadlines and future earning opportunities. Add future earning value separately when that is part of the objective.

First implementation: retain fastest, conservative, and balanced candidates for the leading goals. Later, keep a capped Pareto set of arrival-time/risk labels. Earlier arrival dominates a later one only if the required waiting/continuation is feasible and does not create an unaccounted risk or decay cost. Do not let label counts grow without a budget.

The current survival numbers are heuristics, not calibrated independent probabilities. Do not blindly replace a risk coefficient with `1/lambda` and call it exact. Validate the route rankings first.

### B. Separate forecast horizon from economic horizon

`H=16` should describe how far detailed police prediction is trusted, not a rule forbidding every profitable tour longer than 16 actions.

Use a detailed time-expanded near-term model, then a coarse tail estimate to a deposit or continuation state. Extend the detailed prefix only for the best long candidates or near a TTL/endgame boundary. Only the current observation is exact; even near-term police predictions can be wrong. A static shortest path through the tail is an estimate, not proof that it will remain open. A lower bound on travel time can prune impossible tours, but cannot certify completion before tick 300.

Test a safe 17-action tour, an uncertain tail that later closes, and a tour that reaches a safehouse at the final tick but lacks the action to deposit. Loaded-runner fallback alone does not solve the current empty-runner long-tour exclusion.

### C. Optional later step: safe-interval planning

If longer forecasts make dense time-indexed tables expensive, represent stretches of safe occupancy by intervals and search `(node, safe_interval)` states. Explicitly check edge availability and wait legality, not just safe endpoints.

Safe Interval Path Planning and its anytime extension provide a researched starting point for this compression. Their deterministic planning guarantees do not turn our uncertain police predictions or custom cash objective into guaranteed-safe/optimal game plans. [CMU: Anytime Safe Interval Path Planning for Dynamic Environments](https://publications.ri.cmu.edu/anytime-safe-interval-path-planning-for-dynamic-environments).

This is lower priority than correcting the current exclusions and objective. Under the confirmed one-tick movement premise, do not add mid-edge kinematics just to make the planner more complicated.

## 10. Value the position after banking

Depositing secures the bag, but the runner remains in the world. The previous seed-205 capture occurred after banking, so a model that stops at DEPOSIT misses the future cost of the trap.

For a complete tour, evaluate:

\[
J(\pi)=\mathbb E[\text{cash banked by }\pi]
      +V_{empty}(s_{deposit},R-T_{\pi}).
\]

Approximate `V_empty` with reachable unclaimed drops, safe departure options, remaining time, and only cautiously estimated future spawns. Two to four simulated actions after the first deposit may already distinguish a trapped safehouse from one with useful exits.

Do not subtract the already-banked bag if the runner is captured afterward; only future earning opportunities are lost. Do not blindly avoid a threatened safehouse when it is the only way to bank a large bag before time runs out. At the end of the match, the value of post-deposit positioning must approach zero.

For an empty runner with no profitable current drop, test repositioning toward locations with good access to several money spots and safehouses. Estimate spawn opportunities from observations with strong smoothing, then reduce speculative repositioning as the horizon shrinks. A guaranteed current pickup should not be displaced by an unsupported story about future spawns.

**Acceptance:** two safehouses with equal bank value but different departure prospects; a last-action deposit; an empty-map state; and multiple friendly runners that should not all idle at one location.

## 11. Better handling of uncertainty and competition

### Police scenarios instead of one overconfident trajectory

Keep observed current edge legality exact. For future decisions, test a small set of patrol scenarios: continuing the current velocity, plausible turns when supported by past innovations, and a conservative short-term envelope. Keep each officer's errors separate rather than letting one officer's turn inflate uncertainty everywhere indefinitely.

Evaluate complete candidate plans in the same scenario set. Estimate expected banked reward and, if useful, the average of the worst few outcomes. Introduce a downside penalty only after testing its effect on the specified score objective. Avoid multiplying independent per-tick survival guesses when the same patrol error persists over several ticks.

Start with 4–8 short scenarios for only the leading 4–8 plans. This is an initial profiling target. Long-horizon worst-case reachable disks can block nearly the entire map; use them sparingly near the immediate safety boundary. Hidden goals remain hidden.

Do not charge capture loss twice: if scenario reward already removes wiped cash, an added penalty must represent an intentional downside preference or unmodeled future loss, not another copy of the same lost bag.

### Opponent beliefs, only after the core upgrades work

The previous fixed .80 discount near vanished drops lost banked cash. Do not reintroduce it unchanged.

A missing unexpired drop, after excluding our own confirmed collection and known cleanup, can support an uncertain opponent-location belief. Propagate that belief through legal actions under a few plausible opponent policies. Align the event with the observation/action order; do not invent multiple movements in one tick.

Estimate the probability that a candidate drop remains collectable at our arrival, including the race on the COLLECT action itself. Apply that uncertainty to **new-drop reward**, not money already in our bag. A failed pickup still incurs travel, action time, existing-bag decay and a continuation decision; do not pretend the entire failed tour cost vanishes.

Use broad beliefs when opponent identity/count is unknown. Expiration and unconfirmed cleanup floors are alternative disappearance explanations. Tie priority is useful only if the official resolution order is confirmed. Do not infer exact enemy coordinates from weak evidence or seed knowledge.

**Keep this only if** gains persist against several opponents, on both seats, and beyond the maps used to tune the belief model. Fewer collection races is a diagnostic, not the winning objective.

### Assign complete tours if there are multiple friendly runners

The current primary-target Hungarian plus secondary-conflict repair can discard good alternatives. Generate roughly 5–8 complete tours per runner, including bank/idle. Each option carries its drop reservations, expected banked value, finish state and first action.

Choose one option per runner with no incompatible drop claims. For a small team, a bounded branch-and-bound search can use the sum of remaining runners' best unconstrained options as an optimistic bound. Four runners with six options yield 1,296 combinations before pruning; that is an example size, not a runtime guarantee. Use a beam or the existing Hungarian method as a fallback when the team is larger.

Reserve actual drops and respect their collection order on a shared node. Do not add runner-runner collision constraints if the engine permits co-location. This upgrade cannot help the stock one-runner-per-bot scenario by itself.

## 12. Make the additional search genuinely anytime

The current `BudgetExpired` handler returns the initial generic fallback. A better completed plan found earlier in the tick can therefore be lost.

Maintain a **complete valid incumbent for all runners**:

```text
receive and parse state; start the shared deadline
incumbent = legal HOLD / deposit / escape actions
update observations and confirmed inventory
try cheap direct-bank and pickup plans
publish a complete validated assignment as incumbent
while sufficient time remains:
    extend promising complete plans / search partial states
    publish only a better globally consistent complete assignment
validate incumbent, record the actions actually emitted, flush one JSON line
```

Partial assignments are not safe incumbents if two runners may claim the same drop. Cached routes from the previous tick must be revalidated against current state before reuse. Separate essential graph construction from optional APSP so an interrupted precompute can resume instead of starting over forever.

An initial absolute-time envelope to profile is:

| Elapsed time | Work |
|---|---|
| 0–10 ms | Parse, trivial valid response, urgent deposits/escapes |
| 10–50 ms | Model update, forecasts, cheap route candidates |
| 50–155 ms | Beam search and selective scenario evaluation |
| 155–185 ms | Joint assignment and local plan improvements |
| 185–210 ms | Finish validation, state bookkeeping and serialization reserve |

These are **targets**, not promises. Use measured tail latency, remaining budget and input size to skip or shrink stages. Keep the absolute 210 ms deadline; do not spend 190 ms merely because old average runtime was 20 ms. Python scheduling and judge hardware differ, so a cooperative watchdog is not an OS-level hard guarantee.

Before switching languages, profile the actual bottleneck. Reusing forecasts, avoiding repeated tiny allocations, caching exponentials, reducing target tables and stopping weak branches can be enough. A C++ port is a later option if a tested algorithm demonstrably needs more computation, not an algorithmic improvement by itself.

## 13. Validation plan and promotion criteria

Use the following order so a good-looking result is not an engine-model mistake.

1. **Transition oracle:** hand-checked decay/order/capacity examples for each supported engine profile.
2. **Tiny optimal oracle:** exhaustive action search on small deterministic graphs to verify economic decisions and pruning rules. Include the safehouse lock, endgame lock, mixed bag and intermediate-deposit cases.
3. **Protocol/robustness tests:** preserve one flushed JSON line, legal current edges, stunned runners, malformed input recovery, sparse IDs and disconnected graphs. Test forced interruption in several search phases.
4. **Ablations:** enable exactly one feature at a time, then combine the promising ones. Compare cash and runtime with the previous frozen source.
5. **Stronger opponents:** current frozen bot, supplied baseline, a hop-greedy decay-aware collector, a frequent-deposit bot, and selected candidate policies. Include solo games to isolate our own money losses.
6. **Fresh evaluation:** reserve untouched seeds after tuning. Old seeds 1–3, 101–110 and 201–205 are regression maps now, not fresh evidence. For example, reserve disjoint new seed ranges for development, validation and a final 50–100-map evaluation when runtime allows.

Report at least mean cash, median and a low percentile, cash decay loss, capture loss, overflow waste, unbanked cash, rejected actions, misses/DQs, p95/p99/max response time and memory high-water mark. Report win rate separately if relevant. Bootstrap or summarize paired differences by **map seed**, keeping both seats in the same resampled unit; thousands of ticks from one match are not thousands of independent performance samples.

Compare across relevant decay profiles, not just the easiest one. If the organizers provide an exact rule, give that profile primary weight and use the others as robustness checks. Do not silently replace a score gain with a capture-count gain. Our last review increased average cash slightly while lowering wins: the objective must stay explicit.

Suggested promotion gate:

- Exact transition and protocol tests pass.
- No unexplained accounting discrepancy or deadline miss.
- The final frozen candidate improves the specified objective on unused maps against meaningful opponents, with uncertainty reported.
- Weak-case performance and runtime remain acceptable; any tradeoff is stated.
- Source hash, engine profile, opponent versions and seed list are saved.

If the evidence is mixed, keep the simpler incumbent and preserve the experiment. Do not claim a percentage gain before running these comparisons.

## 14. Suggested future work units

Each row should be one independently reviewable change, rather than one large rewrite.

| Work unit | Main code area | Required evidence |
|---|---|---|
| Align entry point and benchmark imports | Metadata, tests, runner helper | Actual renamed file launches and is hashed |
| Add decay test profiles and accounting | Separate arena adapter | Hand-calculated transitions and money conservation |
| Fix exposure counting and unjustified locks | `Bot.plan`, transition simulator | Exact examples in sections 4 and 7 |
| Add confirmed lot/model tracking | `Tracker` / `InventoryModel` | Accurate forecasts, contested pickup reconciliation |
| Preserve best complete incumbent | `Bot.decide`, budget handling | Forced-timeout tests at multiple checkpoints |
| Add route alternatives and horizon tail | `Router`, route records | Two-route tradeoffs, 17-tick tour, deadline rejection |
| Add multi-deposit beam search | `Bot.plan` / separate event-search helper | Tiny oracle and depth-2 ablation |
| Add post-deposit value | Terminal rollout/evaluator | Trap versus large-bag banking tradeoff |
| Add team tour selection, if applicable | Assignment stage | Exhaustive tiny assignment comparisons |
| Add uncertainty/opponent model, if justified | `Forecast`, belief tracker | Calibration and cash gains on fresh opponent matches |

The most promising practical package is **correct decay accounting + removal of unjustified exclusions + a bounded multi-deposit search that always keeps a valid incumbent**. More advanced routing and opponent modeling should earn their place through experiments, rather than being assumed to make the bot unbeatable.

## Evidence and reading

Local evidence: [current source](submission/Coder.py), [engine](practice_arena/practice_arena.py), [strategy](STRATEGY.md), and [previous improvement review](benchmarks/review/REVIEW.md). Historical documents still contain the old filename; use section 1 to align it before future runs.

The equations, counterexamples and game-specific proposals in this document are derived for the stated models. The two linked primary references above explain general planning patterns; neither establishes that these proposals outperform other Subway Escape bots. No new tournament result is claimed here.
