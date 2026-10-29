# Scoped roadmap upgrades: implementation and verification

Date: 2026-10-29. Canonical source: `submission/my_bot.py`.

**The requested changes are implemented and all correctness checks pass. The
benchmarks do not establish an overall score improvement.** Stock-arena average
cash is effectively unchanged; the two carried-decay profiles scored lower on
this fixed regression set. The previous source remains in `bot_before.py` for
comparison. This candidate should not be described as a proven stronger tournament
bot based on these results.

## Source and scope

* Before SHA-256: `eaa2525e975e1c95e4b8f1b464d464961ac6b93ee3389670449d75d12b04d844`.
* After SHA-256: `12a91a4376b32956d8e4b0834e82cb52ad18397bb9ed299d95bf858b409b1705`.
* `my_bot.py` already contained the latest reviewed code when this task started.
  The source was frozen to `bot_before.py` before edits.
* `submission/Coder.py` now imports the canonical implementation and calls its
  `main`; tests confirm both imports expose the same `Bot` class. Launch metadata,
  tests and benchmark defaults all use `my_bot.py`. Registration fields were not
  changed. The canonical file remains a standalone standard-library submission.
* The 210 ms cooperative budget, forecast horizon 16, risk setting and depth-2
  architecture are retained.

## Implemented changes

### Planning decisions and exposure counts

Immediate banking competes with single-drop and depth-2 tours. The unconditional
safehouse and `rem <= td+2` locks are gone. Tours can finish within all remaining
actions when they take at most four actions; longer pickup tours reserve one extra
tick. Direct banking can still use the final available action.

Capacity is projected at the pickup event. Full inventory now no longer prevents
planning a later pickup if leakage creates space. Immediate COLLECT still requires
room in the actual current balance.

The explicit test convention is **carried leakage after actions**, with DEPOSIT
removing inventory first. For a tour with `total` actions, existing inventory
has `total-1` future leakage applications. A new lot collected at offset `a` has
`total-1-a`. Immediate DEPOSIT therefore has zero future decay exposure. This is
a supported experimental convention, not a claim that the hidden official timing
has been independently confirmed.

### Complete anytime incumbent

All single-drop rows and private bank/idle options are assigned with Hungarian
matching, checked tactically, and validated before entering chain evaluation.
That complete disjoint response becomes the incumbent. An interruption during
chain search or chain conflict repair returns it. State tracking records the
validated actions actually selected, including when a budget exception occurs.

If computation expires before a complete single-drop assignment is available,
the initial legal bank/escape/HOLD response is still used. Synthetic tests force
both later interruption paths; measured averages alone do not verify a watchdog.

### Confirmed inventory lots

`Tracker.lots[runner_id]` stores current `(amount, leak_lambda)` pairs. Positive-
decay forecasts sum the lots' individual exponentials rather than using one fixed
weighted rate for an entire mixed bag. Every observation reconciles total modeled
inventory to the received balance. A single unidentified aggregate lot learns
from quiet balance transitions; genuine mixtures preserve their component priors.

A COLLECT request records a pending acquisition. The following observation must
show the drop missing **and** a positive cash increment over the predicted
existing bag consistent with the expected capacity-limited receipt. The receipt
check allows `max(1e-5, 5% of expected receipt)` for model/rounding uncertainty.
A vanished contested drop without a corresponding balance increment creates no
new lot. Confirmed lot amounts use the observed residual, not an assumed full drop.
Actual deposits/captures clear lots. A successful tiny collection can still be
recognized when total bag value fell because the existing bag leaked more than
the new receipt.

This is not a full engine-model classifier. New lots retain their drop lambdas as
priors once carried decay has been observed. If the actual engine applies one
unrelated global carry rate, component predictions may be imperfect even though
the observed total is reconciled. The uniform-rate benchmark below deliberately
tests that distinct assumption. The exact official carry composition remains a
material unknown.

### Safehouse return beyond the forecast horizon

`Router` now records the **actual hop count** and next node of the observed
multi-source safehouse path. The existing `safe_dist` remains a risk-weighted
cost and is never treated as a number of ticks.

When the detailed bank table cannot cover a return extending beyond the horizon,
the planner can price that observed-map tail, including the separate DEPOSIT
action. Every edge still inside the detailed forecast window is checked against
its predicted availability. The fallback cannot override an obstruction on a
route that fits entirely inside the detailed window. A tested 17-action tour is
now considered with the default 16-tick forecast.

The part beyond the forecast is an estimate, not a guarantee that police will
leave it open. Actions are replanned from the next observation. The same deadline
and endgame buffer apply to estimated tails.

## Test environment

The reference `practice_arena/practice_arena.py` is unchanged. The separate
`practice_arena/decay_arena.py` subclass adds carried leakage after the reference
step. This ordering is equivalent for cash to applying leakage after actions and
capture, before the next observation; spawning and tick increment do not otherwise
change inventory.

Three profiles were checked:

1. **Stock zero decay:** the original arena is used directly.
2. **Global carry lambda .02:** every runner's remaining bag is multiplied by
   `exp(-.02)` each step. Already deposited cash is unaffected.
3. **Independent lots:** received lots retain each drop's `leak_lambda` and decay
   separately. The practice drop rates remain in the original .004–.02 range.

The latter two are explicit experimental profiles, not the unavailable official
engine. The adapter also records cumulative carried-decay loss.

## Correctness checks

**55 tests pass** through `python -m unittest discover -s tests -v`.
The repository's six protocol scenarios pass for both the canonical launch command
and `Coder.py`. Python compilation checks pass.

New cases include:

* tiny safehouse bag versus an expiring neighboring drop;
* feasible three-action endgame pickup and the requested long-tour buffer;
* full-now inventory with capacity available after movement/leakage;
* immediate deposit with zero exposure and collection followed by two moves and
  deposit with exactly three leakage applications;
* exact mixed-lot forecasting, balance reconciliation, capture/deposit resets,
  and both successful and contested vanished-drop pickups;
* forced expiration in chain evaluation and in the later assignment stage,
  preserving a complete disjoint single-drop incumbent;
* 17-action tours, real hop counts, known future blocks and the detailed prefix
  of a longer static tail;
* an actual bot collecting and banking in zero, uniform and independent-lot
  decay arenas, with hand-calculated deposit totals;
* canonical and compatibility entry points exposing the same implementation.

Two historical test expectations were updated for the requested behavior: a
five-action pickup tour needs six remaining actions under the new one-tick buffer,
and the long-return fallback case now removes an otherwise profitable current-node
drop so it continues to test banking rather than opportunistic collection.

## Before/after benchmarks

Every match lasts 300 ticks. Competitive zero/uniform sets use seeds 101–110,
both seat orders (**20 matches per version/profile**). Independent-lot competitive
tests use seeds 101–105, both seats (**10 matches per version**). Solo sets use
201–205 (**five matches per version/profile**). These are known regression seeds,
not untouched holdout evidence. No hyperparameters were tuned against these runs.

All competitive sets use actual subprocesses and JSON pipes. Solo runs use the
same engine step with in-process bot adapters. All before results were rerun from
the frozen previous source using the same selected engine profiles. There are
**130 final before/after arena matches** in total, excluding prototype debugging.

| Profile | Competitive matches per version | Before mean banked | After mean banked | Change | Wins before → after |
|---|---:|---:|---:|---:|---|
| Stock zero decay | 20 | 19,525.38 | 19,520.72 | -0.024% | 17/20 → 16/20 |
| Global carry lambda .02 | 20 | 17,859.14 | 17,685.63 | -0.972% | 19/20 → 18/20 |
| Independent lots | 10 | 17,826.79 | 17,156.37 | -3.761% | 10/10 → 8/10 |

The wins above are against the supplied baseline in each version's shared-map
matches, not direct games between the previous and updated bot. Policies alter
shared-drop availability and can alter later RNG consumption; paired seeds do
not give identical future worlds after policies diverge.

| Solo profile, five maps each | Before mean banked | After mean banked | Change | Captures, total before → after |
|---|---:|---:|---:|---|
| Stock zero decay | 18,607.62 | 18,607.62 | 0.000% | 1 → 1 |
| Global carry lambda .02 | 17,269.04 | 17,256.88 | -0.070% | 2 → 1 |
| Independent lots | 17,725.07 | 17,704.38 | -0.117% | 2 → 1 |

The remaining solo capture in the updated runs is seed 204's unavoidable start
inside a police circle with all exits blocked. Competitive captures were 0 → 0
in stock, 2 → 1 under global leakage, and 0 → 0 with independent lots. Fewer
captures do not establish improvement in the specified banked-cash objective.

### Timing and validity of the updated bot

| Competitive profile | Mean response | Mean per-match p95 | Maximum including startup |
|---|---:|---:|---:|
| Stock zero decay | 27.80 ms | 35.95 ms | 132.17 ms |
| Global carry lambda .02 | 27.52 ms | 35.70 ms | 127.38 ms |
| Independent lots | 27.39 ms | 35.83 ms | 115.00 ms |

The updated bot had zero missed replies, zero disqualifications and zero final
carried cash on every final evaluated map. Solo runs had zero rejected actions.
Competitive rejected actions averaged 1.85, 2.10 and 2.60 respectively; recorded
events attribute them to COLLECT attempts whose drops were already removed when
actions were applied. These are opponent races, not invalid JSON or illegal edges.

Some suites ran concurrently, so latency reflects host contention and is not a
controlled speed comparison between versions. The cooperative budget is still
210 ms; every measured final reply was below 250 ms. Process-mode watchdog counts
are unknown/null. In-process solo runs had no watchdog activations. Memory
high-water use and arbitrary-input/OS runtime guarantees were not established.

## Evidence and reproduction

`comparison.json` combines summaries and score deltas. The raw files
`before_{zero,decay,lots}_{head,solo}.json` and
`after_{zero,decay,lots}_{head,solo}.json` include source hashes and individual
matches. Every final after hash matches the current canonical source above.

`bot_tail_prototype.py` and `prototype_*.json` preserve a preliminary implementation
whose static tail could override a known near-term obstruction. It was corrected,
given explicit regression tests, and excluded from the final comparisons.

From the repository root:

```powershell
python -m unittest discover -s tests -v
python tools/check_bot.py --team-info submission/team_info.json
python tools/check_bot.py --bot "{python} submission/Coder.py"

# Competitive, actual JSON subprocesses
python tools/benchmark_bot.py --process --seed 101 --runs 10 --output benchmarks/roi/after_zero_head.json
python tools/benchmark_bot.py --process --seed 101 --runs 10 --carry-decay .02 --output benchmarks/roi/after_decay_head.json
python tools/benchmark_bot.py --process --seed 101 --runs 5 --carry-mode per-drop --output benchmarks/roi/after_lots_head.json

# Solo, unchanged engine step plus the explicitly selected decay adapter
python tools/benchmark_bot.py --solo --seed 201 --runs 5 --output benchmarks/roi/after_zero_solo.json
python tools/benchmark_bot.py --solo --seed 201 --runs 5 --carry-decay .02 --output benchmarks/roi/after_decay_solo.json
python tools/benchmark_bot.py --solo --seed 201 --runs 5 --carry-mode per-drop --output benchmarks/roi/after_lots_solo.json
```

To rerun a before comparison, append `--champion benchmarks/roi/bot_before.py`
and use the corresponding `before_...json` output path. The filename selector
changes both the imported bot and the subprocess command/source hash.

The requested edge cases and interruption behavior are now represented and tested.
These changes alone did not raise average score on this regression matrix.
The official carry rule and further policy evaluation are needed before claiming
that the current candidate should replace the saved tournament version.
