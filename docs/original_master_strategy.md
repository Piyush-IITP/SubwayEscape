# Subway Escape — AI $\times$ Maths Hackathon Master Strategy & Architecture

## 1. Executive Summary & Core Game Mechanics
**Objective:** Control autonomous runners across a weighted subway graph over an exact horizon of $T_{\max} = 300$ ticks to maximize total capital **deposited into safehouses**.

### Critical Rules & Official Clarifications
1. **Horizon & Unbanked Loot:** Each match lasts $300$ ticks. Only capital deposited via the `DEPOSIT` action at a safehouse counts toward the final score. Any loot still carried at tick $300$ is worth $0$.
2. **Any-Safehouse Deposit Rule (FAQ #1):** Although drops may list a `target_safehouse_node`, multiple safehouses exist and **depositing at any safehouse node banks the cash**. Routing must always target whichever safehouse maximizes expected banked value.
3. **Dual Exponential Decay (FAQ #2):**
   - Ground drops decay every tick according to:
     $$M(t) = M_0 \cdot e^{-\lambda t}$$
     Drops vanish when they hit the engine's minimum value threshold floor or when their Time-To-Live ($\text{TTL}$) expires.
   - **Carried inventory also decays every tick after collection** at a leakage rate $\lambda_{\text{carry}}$ similar to the drop's `leak_lambda` ($\lambda_d$).
4. **Tick-1 Startup Grace & Per-Tick Deadlines (FAQ #3):**
   - Maximum response time is $1.0\text{ s}$ per tick ($256\text{ MB}$ memory limit) via interactive `stdin`/`stdout` JSON streams.
   - **Tick 1 provides extra startup grace** in both the practice arena and official judging environment. Use Tick 1 for heavy graph precomputation and warm-ups.
   - Failing to return a valid JSON action within the time limit for $3$ consecutive ticks causes immediate disqualification.
5. **Police Patrols, Dynamic Edge Weights, and Capture Penalties:**
   - Police move continuously using kinematic vectors $(x, y, v_x, v_y)$ and project circular hazard zones of radius $R_{\text{capture}}$.
   - As police approach an edge, its `current_weight` inflates non-linearly above its static `base_weight`. If a police officer blocks an edge completely, its weight spikes to $\infty$.
   - Entering a police capture circle causes an immediate **$3$-tick stun** (`status: "STUNNED"`) and **wipes $100\%$ of carried loot to $0$**. Already deposited loot is permanently safe.
6. **Available Actions per Runner per Tick:**
   - `TRAVERSE`: Move along a valid incident edge toward `target_node`.
   - `HOLD`: Remain stationary at the current node or mid-edge for $1$ tick to let hazards pass.
   - `COLLECT`: Pick up an available money drop at the runner's current node.
   - `DEPOSIT`: Unload carried inventory at a safehouse node.

---

## 2. Phase 0: Repository & Engine Reverse-Engineering Checklist
Before writing heuristic parameters, inspect the repository code (simulator/engine files, starter templates, config files, or sample logs) to extract exact answers to these $6$ mechanics:
1. **Exact Traversal Mechanics:** How does `current_weight` translate into travel ticks or progress along an edge? If an edge has weight $W > 1$, is runner position interpolated along $(x, y)$ mid-edge over $W$ ticks, and can a runner reverse direction mid-edge or only `HOLD` / continue `TRAVERSE`?
2. **Exact Carried Decay Formula:** When a runner collects multiple drops with different `leak_lambda` values ($\lambda_1, \lambda_2, \dots$), is the inventory decayed item-by-item, by a value-weighted average $\bar{\lambda}_{\text{carry}}$, or by a global constant?
3. **Edge Weight Inflation Formula:** Inspect how police distance $d(p, e)$ inflates `current_weight` and the exact threshold where `current_weight` becomes $\infty$.
4. **Police Movement Pattern:** Do police move along graph edges between nodes, or do they move in free 2D space and bounce off boundaries?
5. **Multi-Drop / Multi-Action Rules:** If multiple drops exist at the same node, does a single `COLLECT` grab all of them or one per tick? Can multiple runners occupy the same node or collect/deposit simultaneously?
6. **Exact JSON Schema:** Verify all field names for ticks, nodes, edges, runners, drops, police, and output actions.

---

## 3. Mathematical Engine & Decision Calculus

### A. Real-Time Estimation of Carried Leakage Rate ($\hat{\lambda}_{\text{carry}}$)
If the exact composite decay rate of carried inventory is not explicitly provided in the runner state JSON, dynamically infer it on any tick where a runner neither collects nor deposits nor gets stunned:
$$\hat{\lambda}_{\text{carry}}(t) = -\ln\left(\frac{I(t)}{I(t-1)}\right)$$
Maintain a fallback estimate equal to the value-weighted average of collected drops' `leak_lambda`:
$$\bar{\lambda}_{\text{carry}} = \frac{\sum_{i \in \text{bag}} M_i \lambda_i}{\sum_{i \in \text{bag}} M_i}$$

### B. Net Present Banked Value (NPBV) of a Single Drop
Let a runner at position $u$ (at current tick $t_{\text{now}}$) consider collecting drop $d$ at node $v_d$ (with current value $M_d$, leakage rate $\lambda_d$, and remaining lifetime $\text{TTL}_d$) and subsequently banking at the optimal safehouse $s^*$.
Let:
- $\tau_{\text{pick}} = \text{dist}_{\text{safe}}(u, v_d)$ be the predicted travel time from $u$ to $v_d$.
- $1_{\text{collect}} = 1$ tick for the `COLLECT` action.
- $\tau_{\text{bank}} = \text{dist}_{\text{safe}}(v_d, s^*)$ be the predicted travel time from $v_d$ to the best safehouse $s^*$.
- $1_{\text{deposit}} = 1$ tick for the `DEPOSIT` action.

**Feasibility Pruning:** Drop $d$ is strictly infeasible for this runner ($V_{\text{banked}}(u, d) = 0$) if any of the following hold:
1. $\tau_{\text{pick}} \ge \text{TTL}_d$ (drop expires before collection).
2. $M_d \cdot e^{-\lambda_d \tau_{\text{pick}}} < M_{\text{floor}}$ (drop falls below engine cleanup threshold before collection).
3. $t_{\text{now}} + \tau_{\text{pick}} + 1 + \tau_{\text{bank}} + 1 > 300$ (cannot be deposited before match ends).

Otherwise, the **Banked Value** contributed by drop $d$ at the moment of deposit is:
$$V_{\text{banked}}(u, d) = M_d \cdot \exp\left(-\lambda_d \tau_{\text{pick}}\right) \cdot \exp\left(-\lambda_{\text{carry}} \cdot (1 + \tau_{\text{bank}} + 1)\right)$$

### C. Chaining vs. Immediate Deposit Criterion (The Bag-Bleed Tradeoff)
Suppose a runner currently holds inventory $I > 0$ at position $u$.
- **Option 1: Deposit Immediately** at the best reachable safehouse $s_1$ in total time $T_{\text{direct}} = \text{dist}_{\text{safe}}(u, s_1) + 1$:
  $$U_{\text{direct}}(u) = P_{\text{survive}}(u \to s_1) \cdot I \cdot \exp\left(-\lambda_{\text{carry}} T_{\text{direct}}\right)$$
- **Option 2: Detour to Collect Drop $d$, then Deposit** at best safehouse $s_2$ in total time $T_{\text{detour}} = \tau_{\text{pick}} + 1 + \tau_{\text{bank}} + 1$:
  $$U_{\text{detour}}(u, d) = P_{\text{survive}}(u \to v_d \to s_2) \cdot \left[ I \cdot \exp\left(-\lambda_{\text{carry}} T_{\text{detour}}\right) + V_{\text{banked}}(u, d) \right]$$

**Net Marginal Rate of Return per Extra Tick:**
$$\Delta U(u, d) = U_{\text{detour}}(u, d) - U_{\text{direct}}(u)$$
A runner carrying $I > 0$ should **only** detour for drop $d$ if $\Delta U(u, d) > 0$. Notice that the inventory bleed cost:
$$\text{BleedCost}(I) = I \cdot \left(e^{-\lambda_{\text{carry}} T_{\text{direct}}} - e^{-\lambda_{\text{carry}} T_{\text{detour}}}\right)$$
scales linearly with $I$. When $I$ is large, $\text{BleedCost}(I)$ naturally dominates small drops and forces an immediate deposit without arbitrary hard-coded inventory caps.

### D. Depth-2 Multi-Drop Tour Lookahead (Cluster Chaining)
Single-step greedy evaluation can miss two high-value drops $(d_1, d_2)$ sitting on adjacent nodes far from a safehouse, where going $u \to d_1 \to s^*$ looks mediocre due to the long return trip, but $u \to d_1 \to d_2 \to s^*$ amortizes the safehouse trip across both drops.
- For the top $K \le 15$ candidate drops $d_1$, also evaluate depth-2 chains $(u \to d_1 \to d_2 \to s^*)$ where $d_2$ is within a short hop radius of $d_1$:
  $$U_{\text{chain2}}(u, d_1, d_2) = P_{\text{survive}} \cdot \left[ I \cdot e^{-\lambda_{\text{carry}} T_{12}} + M_{d_1} e^{-\lambda_{d_1} \tau_1} e^{-\lambda_{\text{carry}}(T_{12} - \tau_1)} + M_{d_2} e^{-\lambda_{d_2} \tau_2} e^{-\lambda_{\text{carry}}(T_{12} - \tau_2)} \right]$$
- Score each candidate first target $d_1$ by the maximum of its single-drop efficiency and its best depth-2 chain efficiency:
  $$\text{Efficiency}(u, d_1) = \max\left( \frac{\Delta U(u, d_1)}{T_{\text{detour}} - T_{\text{direct}}}, \max_{d_2} \frac{U_{\text{chain2}}(u, d_1, d_2) - U_{\text{direct}}(u)}{T_{12} - T_{\text{direct}}} \right)$$

---

## 4. Five Championship-Winning Algorithmic Pillars

### Pillar 1: Spacetime Kinematic Police Prediction & Time-Dependent Dijkstra
Routing on static `base_weight` or instantaneous `current_weight` fails because police move during traversal.
1. **Kinematic Forecasting:** For every police officer $p$ with state $(x_p, y_p, v_{x,p}, v_{y,p})$ and radius $R_p$, predict their future position at lookahead offset $\Delta t \in \{0, 1, \dots, H\}$ (e.g., $H = 25$ ticks):
   $$\hat{\mathbf{x}}_p(t + \Delta t) = \mathbf{x}_p(t) + \Delta t \cdot \mathbf{v}_p$$
   *(If the engine constrains police to graph edges or reflects them at map boundaries, use the exact reflection/patrol rule found in Phase 0).*
2. **Continuous Edge-Segment Collision Check:** When evaluating traversal of edge $e = (a, b)$ starting at time $t + \Delta t$ and taking duration $w_e$, compute the minimum Euclidean distance $d_{\min}(e, p, \Delta t)$ between the runner's interpolated position $\mathbf{r}(\tau)$ for $\tau \in [\Delta t, \Delta t + w_e]$ and $\hat{\mathbf{x}}_p(t + \tau)$.
3. **Spacetime Risk Cost & Survival Probability:**
   - If $d_{\min} \le R_p + \epsilon_{\text{hard}}$, mark the traversal at time $\Delta t$ as **lethal/blocked** ($P_{\text{survive}} = 0$, cost $= \infty$).
   - If $R_p + \epsilon_{\text{hard}} < d_{\min} \le R_{\text{influence}}$, predict the inflated dynamic weight $\hat{w}_e(\Delta t)$ and multiply path survival probability by:
     $$p_{\text{edge}} = 1 - \exp\left(-\alpha \cdot (d_{\min} - R_p)^2\right)$$
   - Incorporate `HOLD` transitions $(u, \Delta t) \to (u, \Delta t + 1)$ directly into the spacetime A* / Dijkstra search so the router automatically discovers paths where waiting $1$–$2$ ticks at a safe node lets a police officer clear a choke point!

### Pillar 2: Multi-Source Safehouse Voronoi Routing
Because depositing at **any** safehouse is valid:
- Run a single **Multi-Source Dijkstra** initialized with all safehouse nodes $\{s_1, s_2, \dots, s_m\}$ at distance $0$.
- In one $O(E \log V)$ pass, compute $\text{dist}_{\text{safe}}(v, s^*)$ and the optimal safehouse pointer $s^*(v)$ for every node $v \in V$.
- If a police patrol approaches safehouse $s_1$, its incoming edge weights inflate and the Voronoi boundary shifts automatically, redirecting runners to $s_2$ with zero special-case code.

### Pillar 3: Global Multi-Runner Assignment (Hungarian / Min-Cost Max-Flow)
Never let two runners greedily chase the same drop.
1. Construct a reward matrix $R[r][j]$ for runners $r \in \{1, \dots, N_R\}$ and targets $j \in \{d_1, \dots, d_M\} \cup \{\text{SAFEHOUSE}_r\}$.
2. Set $R[r][j]$ to the time-normalized expected value gain of assigning runner $r$ to target $j$.
3. Solve the **Maximum Weight Bipartite Matching** (Hungarian algorithm or Jonker-Volgenant / successive shortest path) so every runner pursues a globally disjoint target.
4. **Territory Separation Tie-Breaker:** If a runner has no profitable drops left, route them toward the highest expected spawn/cluster centrality node that is maximally distant from other friendly runners.

### Pillar 4: Tactical `HOLD` & Anti-Stun Micro-Controller
Before emitting the final JSON action for runner $r$:
1. Simulate $1$ to $2$ ticks ahead for the chosen `TRAVERSE` action.
2. If the next step brings the runner within $R_{\text{capture}} + \text{safety\_margin}$ of any police officer at $t+1$:
   - Check if `HOLD` at the current node/mid-edge keeps the runner outside $R_{\text{capture}} + \text{safety\_margin}$ at $t+1$ while the police velocity vector $\mathbf{v}_p$ moves away from the edge ($\mathbf{v}_p \cdot (\mathbf{x}_{\text{edge}} - \mathbf{x}_p) < 0$).
   - If `HOLD` is safe and temporary, emit `HOLD` (losing only $\approx \lambda_{\text{carry}}$ of loot for $1$ tick instead of losing $100\%$ of loot + $3$ stunned ticks).
   - Otherwise, pick the safest escape `TRAVERSE` edge that maximizes distance from all nearby police vectors.

### Pillar 5: Hard Endgame Horizon & Zero-Timeout Watchdog
1. **Endgame Bank Lock:** At tick $t$, remaining ticks are $T_{\text{rem}} = 300 - t$. For any runner with $I > 0$, if:
   $$T_{\text{rem}} \le \text{dist}_{\text{safe}}(u, s^*) + 1_{\text{deposit}} + \Delta_{\text{safety\_buffer}}$$
   (with $\Delta_{\text{safety\_buffer}} \approx 2$ ticks), override all drop collection and force immediate safehouse routing + `DEPOSIT`.
2. **Opportunistic Zero-Tick/One-Tick Pickup Along Safehouse Route:** Even when routing to a safehouse, if the runner stands directly on a node with an active drop $d$ and $T_{\text{rem}}$ has at least $1$ extra tick beyond the required deposit time, check if $V_{\text{banked}} > I \cdot (1 - e^{-\lambda_{\text{carry}}})$. If positive, execute `COLLECT` on the way!
3. **Strict Execution Watchdog:**
   - Record `start_time` immediately upon receiving a line from `stdin`.
   - On **Tick 1**, allow up to $1.5\text{ s}$ (or appropriate startup grace) to build fast adjacency structures and base All-Pairs Shortest Paths (APSP).
   - On **Ticks 2–300**, enforce a hard budget of $250\text{ ms}$ (well inside the $1000\text{ ms}$ limit). Pre-populate a fast greedy valid response within the first $5\text{ ms}$ so that even if deeper search is cut short by the timer, a valid JSON response is immediately printed and flushed (`stdout.flush()`).