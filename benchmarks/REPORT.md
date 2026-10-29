# Subway Escape benchmark report

This is the **original 2026-10-28 evaluation**, preserved for comparison. The
current source and 2026-10-29 improvement review are documented in
`review/REVIEW.md`, with final results in `review/holdout_final.json` and
`review/solo_final.json`.

Run on 2026-10-28, Windows, Python 3.13. All matches are 300 ticks and use the
repository's unchanged practice engine. **These results do not establish official
judge performance:** the official engine is absent and differs from the PDF in
several material ways, documented in `../STRATEGY.md`.

## Final evaluation: actual subprocesses and JSON pipes

10 unseen random maps, seeds **101-110**, each played in both seats: **20 matches**.
No parameters were selected on these holdout seeds. Raw per-match statistics,
source SHA-256 and invalid-action events: `holdout_process.json`.

| Metric | New bot | Supplied Python baseline |
|---|---:|---:|
| Average deposited cash | **19,364.66** | 16,705.58 |
| Wins | **18 / 20** | 2 / 20 |
| Average captures | **0.00** | 0.40 |
| Average post-step stunned observations | **0.00** | 4.60 |
| Average unbanked final cash | **0.00** | 254.48 |
| Average response time | **24.13 ms** | 1.02 ms |
| Mean per-match p95 response time | **30.42 ms** | 1.28 ms |
| Maximum response time, including startup | **122.83 ms** | 96.22 ms |
| Missed/invalid-protocol replies | **0** | 0 |
| Disqualifications | **0** | 0 |
| Average rejected game actions | 1.65 | 2.55 |

Average deposited cash improved **15.92%**, or 2,659.08 per match. New-bot score
averaged 19,296.36 in seat 1 and 19,432.95 in seat 2. Seat swapping is important:
the practice engine resolves competing COLLECT actions in fixed bot order.

All **33** rejected new-bot game actions were `COLLECT` attempts for drops already
removed when that action was applied. They are simultaneous opponent-collection
races, not malformed output or illegal traversals. Opponent positions and intended
actions are not exposed, so these races cannot be reliably predicted from the
input. They waste one action but do not count as protocol misses/disqualifications.
All captured stderr files were empty. The source hash matches the original bot
snapshot now archived as `review/bot_before.py`.

The process-mode watchdog counter is not instrumented inside the submission and
is represented by null in both individual and aggregate records; it is unknown,
not proof the cooperative fallback was never used. No actual replies exceeded
the requested 250 ms target in this evaluation.

## Tuning and ablation

Training seeds **1-3**, both seats, six matches per configuration. In-process
execution uses the same arena step/action logic. Raw records: `tuning.json`.

| Horizon | Risk weight | Depth-2 chains | Avg deposited | Avg ms/tick |
|---:|---:|---|---:|---:|
| **16** | **3** | **enabled** | **21,035.79** | **27.34** |
| 24 | 3 | enabled | 21,035.79 | 38.82 |
| 24 | 8 | enabled | 21,035.79 | 38.02 |
| 28 | 6 | enabled | 21,035.79 | 44.00 |
| 24 | 3 | disabled | 20,024.49 | 39.55 |

All configurations won all six training matches and finished with zero unbanked
cash or captures. Chains increased mean cash by **5.05%** over the single-drop
ablation. Longer horizons and stronger risk penalties provided no score gain on
these maps, so defaults are **H=16, risk=3, chains enabled**. This small training
set does not establish that those values are universally optimal.

After tuning began, spatial-cell hazard evaluation replaced the equivalent full
node scan; a current multi-source fallback for routes beyond the forecast horizon
and a 24-target memory cap were also added. These are runtime and robustness changes;
latency should be compared within this table, not treated as
a controlled speed comparison to final holdout timing. The final subprocess
evaluation ran the final implementation. CPU contention and OS scheduling also
affect timing.

## Independent solo checks

Seeds **201-205**, five in-process matches without competitors; `solo.json`.

* Average deposited cash: **18,426.02**.
* Captures: **2 total**, mean **0.40**; mean post-step stunned observations **3.80**.
* Unbanked cash at the end: **0 on every map**.
* Rejected actions, missed replies, disqualifications and watchdog fallbacks: **0**.
* Mean latency **25.51 ms**; maximum **46.38 ms**.

These scores are not directly comparable with head-to-head scores: maps, runner
counts and the shared drop supply differ. The captures demonstrate that a local
linear patrol forecast is not a guarantee of survival.

## Correctness and robustness

**26 tests passed**, including engine-oracle checks for exact edge inflation,
one-tick movement, one-drop collection and overflow removal, missing carried
decay/cleanup floor, and stun reset/recovery. Bot cases cover TTL=1, exact final
deposit boundary, any-safehouse deposits, capacity and bag detours, no safehouse,
disconnected graphs, sparse IDs, stunned/empty runners, unknown mid-edge states,
decay estimation with capture exclusion, zero decay, blocked-edge waiting,
multi-runner/chain reservation conflicts and long-return fallback. Hungarian
matching was compared to exhaustive enumeration on 48 random small matrices.
Malformed JSON followed by a valid input was checked through a real subprocess.

The repository's six protocol scenarios also passed from the submission directory
using `team_info.json`. Compilation checks (`py_compile`) passed. A synthetic
1,000-node line map with a 50 ms budget returned a legal bank-route fallback in
**50.63 ms**; an already-expired watchdog is covered by the test suite.

No hard OS scheduling or arbitrary-input runtime guarantee is claimed. The
cooperative default deadline is 210 ms, leaving headroom for validation and
serialization. The kit does not expose the official engine's mid-edge schema,
carry-decay composition or patrol decisions, so those cannot be validated here.

Reproduction commands and architecture details are in `../docs/BOT_GUIDE.md`.
