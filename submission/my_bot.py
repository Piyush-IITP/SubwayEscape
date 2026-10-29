#!/usr/bin/env python3
"""Persistent, standard-library-only Subway Escape bot. See ../STRATEGY.md."""
import heapq
import json
import math
import sys
import time
from collections import deque

INF = float('inf')
BAD = (INF, 1000000, 0.0, -1)
TURN_BUFFER = .35
EDGE_RISK_WEIGHT = .12


class BudgetExpired(Exception):
    pass


class Budget:
    def __init__(self, seconds=.210, started=None):
        self.deadline = (time.perf_counter() if started is None else started) + seconds

    def check(self):
        if time.perf_counter() >= self.deadline:
            raise BudgetExpired()


def action(rid, kind='HOLD', target=None):
    result = {'runner_id': rid, 'action': kind}
    if kind == 'TRAVERSE':
        result['target_node'] = target
    return result


def segment_distance_sq(px, py, ax, ay, bx, by):
    dx, dy = bx-ax, by-ay
    length = dx*dx+dy*dy
    q = max(0., min(1., ((px-ax)*dx+(py-ay)*dy)/length)) if length else 0.
    return (px-ax-q*dx)**2+(py-ay-q*dy)**2


class Topology:
    def __init__(self, state, budget):
        self.nodes = state['graph_nodes']
        self.ids = [n['id'] for n in self.nodes]
        self.index = {nid: i for i, nid in enumerate(self.ids)}
        self.n = len(self.ids)
        self.xy = [(n['x'], n['y']) for n in self.nodes]
        self.safe = {i for i, n in enumerate(self.nodes) if n['type'] == 'safehouse'}
        self.spots = [i for i, n in enumerate(self.nodes) if n['type'] == 'money_spot']
        self.adj = [[] for _ in self.ids]
        self.edges = []
        for e in state['graph_edges']:
            a, b = self.index[e['from']], self.index[e['to']]
            k = len(self.edges)
            self.edges.append((a, b, max(0., e.get('base_weight', 1.))))
            self.adj[a].append((b, k))
            self.adj[b].append((a, k))
        self.cells = {}
        for i, (x, y) in enumerate(self.xy):
            self.cells.setdefault((int(x//50), int(y//50)), []).append(i)
        self.base_dist, self.hops = {}, {}
        if self.n <= 200:
            for i in range(self.n):
                budget.check()
                self.precompute(i, budget)

    def precompute(self, start, budget):
        if start in self.hops:
            return
        hops = [1000000]*self.n
        hops[start] = 0
        q = deque([start])
        while q:
            budget.check()
            u = q.popleft()
            for v, _ in self.adj[u]:
                if hops[v] == 1000000:
                    hops[v] = hops[u]+1
                    q.append(v)
        dist = [INF]*self.n
        dist[start] = 0.
        heap = [(0., start)]
        while heap:
            budget.check()
            d, u = heapq.heappop(heap)
            if d != dist[u]:
                continue
            for v, e in self.adj[u]:
                nd = d+self.edges[e][2]
                if nd < dist[v]:
                    dist[v] = nd
                    heapq.heappush(heap, (nd, v))
        self.hops[start], self.base_dist[start] = hops, dist


class Tracker:
    def __init__(self):
        self.previous, self.police, self.rates, self.mid_edge = {}, {}, {}, {}
        self.innovation, self.last_tick = 0., -1
        self.carry_decay_observed = False
        self.drops_on_node = {}
        self.pending_rates = {}
        self.pending_collections = {}
        self.lots = {}
        self.confirmed_collections = set()

    def inventory_value(self, rid, amount, exposures, fallback=.01):
        """Current lots are reconciled to the observation, before future leakage."""
        lots = self.lots.get(rid)
        if self.carry_decay_observed and lots:
            return sum(q*math.exp(-rate*exposures) for q, rate in lots)
        return amount*math.exp(-fallback*exposures)

    @staticmethod
    def reconcile(lots, amount, rate):
        total = sum(q for q, _ in lots)
        if total <= 1e-9:
            return [(amount, rate)] if amount > 1e-6 else []
        scale = amount/total
        return [(q*scale, lam) for q, lam in lots if q*scale > 1e-9]

    def drop_carry_rate(self, drop, fallback):
        # The local engine has no carried leakage. A ground leak is only a prior
        # for new inventory once actual carried decay has been observed.
        return max(0., drop['leak_lambda']) if self.carry_decay_observed else fallback

    def observe(self, state, graph):
        consecutive = state['tick'] == self.last_tick+1
        current_ids = {d['drop_id'] for d in state['active_money_drops']}
        self.confirmed_collections = set()
        self.drops_on_node = {}
        for d in state['active_money_drops']:
            if d['ttl_remaining'] > 0:
                self.drops_on_node.setdefault(d['node_id'], d)
        errors = []
        for p in state['police_officers']:
            old = self.police.get(p['id'])
            if old and consecutive:
                errors.append(math.hypot(p['x']-old['x']-old['vx'], p['y']-old['y']-old['vy']))
        if errors:
            self.innovation = .8*self.innovation+.2*max(errors)
        self.police = {p['id']: dict(p) for p in state['police_officers']}
        for r in state['my_runners']:
            rid = r['id']
            u = graph.index.get(r.get('current_node'))
            self.mid_edge[rid] = u is None or math.hypot(
                r.get('x', graph.xy[u][0])-graph.xy[u][0],
                r.get('y', graph.xy[u][1])-graph.xy[u][1]) > 1e-3
            old = self.previous.get(rid)
            now = r['carrying_loot']
            if now <= 1e-6:
                self.rates.pop(rid, None)
                self.lots.pop(rid, None)
                continue
            if not old or not consecutive:
                self.lots[rid] = [(now, self.rates.get(rid, .01))]
                continue
            loot, kind, status = old
            pending = self.pending_collections.get(rid)
            old_lots = list(self.lots.get(rid, [(loot, self.rates.get(rid, .01))]))
            if (kind in ('HOLD', 'TRAVERSE') and status == 'ACTIVE'
                    and r['status'] == 'ACTIVE' and loot > 1e-6 and 0 < now <= loot):
                sample = max(0., min(.5, -math.log(now/loot)))
                if sample > 1e-10:
                    self.carry_decay_observed = True
                self.rates[rid] = sample if rid not in self.rates else .6*sample+.4*self.rates[rid]
                # A single aggregate lot has no identifiable mixture; the observed
                # transition is its best rate estimate. Preserve genuine mixtures.
                if len(old_lots) <= 1:
                    old_lots = [(loot, sample)]
            if pending is not None and kind == 'COLLECT':
                old_lots = pending['lots']
            decay = self.carry_decay_observed
            advanced = [(q*math.exp(-rate) if decay else q, rate) for q, rate in old_lots]
            if pending is not None and kind == 'COLLECT':
                no_pickup = sum(q for q, _ in advanced)
                received = now-no_pickup
                expected = pending['take'] * (math.exp(-pending['lambda']) if decay else 1.)
                tolerance = max(1e-5, .05*expected)
                # Missing IDs can also mean an opponent won. Confirm only a
                # positive increment consistent with the capacity-limited pickup.
                if (pending['drop_id'] not in current_ids and received > 1e-6
                        and abs(received-expected) <= tolerance):
                    advanced.append((received, pending['lambda']))
                    self.confirmed_collections.add(rid)
                else:
                    prior = pending['prior_rate']
                    if prior is None:
                        self.rates.pop(rid, None)
                    else:
                        self.rates[rid] = prior
            self.lots[rid] = self.reconcile(advanced, now, self.rates.get(rid, .01))
            if self.carry_decay_observed and len(self.lots[rid]) > 1:
                self.rates[rid] = sum(q*rate for q, rate in self.lots[rid])/now
        self.pending_rates = {}
        self.pending_collections = {}
        self.last_tick = state['tick']

    def remember(self, runners, actions):
        by_id = {a['runner_id']: a for a in actions}
        for r in runners:
            kind = by_id[r['id']]['action']
            self.previous[r['id']] = (r['carrying_loot'], kind, r['status'])
            if kind == 'COLLECT' and r['status'] == 'ACTIVE':
                drop = self.drops_on_node.get(r['current_node'])
                if drop is not None:
                    rid, bag = r['id'], r['carrying_loot']
                    take = min(max(0., r['max_capacity']-bag), drop['current_value'])
                    if take > 0:
                        self.pending_collections[rid] = {
                            'drop_id': drop['drop_id'], 'take': take,
                            'lambda': max(0., drop['leak_lambda']),
                            'prior_rate': self.rates.get(rid),
                            'lots': list(self.lots.get(rid, [(bag, self.rates.get(rid, .01))]))}
                        if self.carry_decay_observed:
                            self.rates[rid] = (bag*self.rates.get(rid, .01)+take*drop['leak_lambda'])/(bag+take)
                        else:
                            self.rates.pop(rid, None)
            elif kind in ('COLLECT', 'DEPOSIT') or r['carrying_loot'] <= 1e-6:
                # Preserve the tuned zero/unknown-decay practice policy. A universal
                # drop-lambda model and retaining zero through pickups regressed scores.
                self.rates.pop(r['id'], None)


class Forecast:
    """Observed weights decide now; uncertain linear extrapolation decides later."""
    def __init__(self, graph, state, tracker, horizon, risk, budget):
        self.graph, self.horizon, self.risk = graph, horizon, risk
        self.node_prob, self.open_edges, self.edge_cost = [], [], []
        cops = state['police_officers']
        observed = {(min(e['from'], e['to']), max(e['from'], e['to'])): e['current_weight']
                    for e in state['graph_edges']}
        weights = [observed.get((min(graph.ids[a], graph.ids[b]), max(graph.ids[a], graph.ids[b])), -1.)
                   for a, b, _ in graph.edges]
        explained = []
        for a, b, _ in graph.edges:
            ax, ay = graph.xy[a]
            bx, by = graph.xy[b]
            explained.append(any(segment_distance_sq(p['x'], p['y'], ax, ay, bx, by)
                                 <= (p['radius']+1.)**2 for p in cops))
        for t in range(horizon+1):
            budget.check()
            predicted = [(p['x']+t*p['vx'], p['y']+t*p['vy'], p['radius'],
                          min(2.5, TURN_BUFFER*math.hypot(p['vx'], p['vy'])*min(t, 2))) for p in cops]
            base_uncertainty = min(4., t*(.12+.15*tracker.innovation))
            losses = [0.]*graph.n
            for px, py, radius, turn_buffer in predicted:
                uncertainty = base_uncertainty+turn_buffer
                reach = radius+7.+uncertainty
                # Query only nearby precomputed cells; far nodes have exactly zero
                # risk under this model. Cap pathological radius queries by scanning.
                xmin, xmax = int((px-reach)//50), int((px+reach)//50)
                ymin, ymax = int((py-reach)//50), int((py+reach)//50)
                if (xmax-xmin+1)*(ymax-ymin+1) > len(graph.cells)*2:
                    nearby = range(graph.n)
                else:
                    nearby = [u for cx in range(xmin, xmax+1) for cy in range(ymin, ymax+1)
                              for u in graph.cells.get((cx, cy), ())]
                for u in nearby:
                    x, y = graph.xy[u]
                    clearance = math.hypot(x-px, y-py)-radius
                    if clearance <= 0:
                        losses[u] = INF
                    else:
                        losses[u] += .15*max(0., 1.-clearance/(7.+uncertainty))**2
            probs = [math.exp(-loss) for loss in losses]
            self.node_prob.append(probs)
            opened, costs = [], []
            for k, (a, b, base) in enumerate(graph.edges):
                if k % 128 == 0:
                    budget.check()
                w = weights[k]
                if t == 0:
                    ok = math.isfinite(w) and w >= 0
                elif (w < 0 or not math.isfinite(w)) and not explained[k]:
                    ok = False  # unknown closure must not be imagined away
                else:
                    ax, ay = graph.xy[a]
                    bx, by = graph.xy[b]
                    ok = all(segment_distance_sq(px, py, ax, ay, bx, by) > (radius+turn_buffer)**2
                             for px, py, radius, turn_buffer in predicted)
                opened.append(ok)
                costs.append(EDGE_RISK_WEIGHT*min(3., max(0., w-base)/max(base, 1.)) if w >= 0 else 0.)
            self.open_edges.append(opened)
            self.edge_cost.append(costs)

    def viable_next(self, node, t=1):
        if t > self.horizon or self.node_prob[t][node] > 0:
            return True
        return any(self.open_edges[t][e] and self.node_prob[t][v] > 0
                   for v, e in self.graph.adj[node])


class Router:
    def __init__(self, graph, forecast, budget):
        self.g, self.f, self.budget = graph, forecast, budget
        self.safe_hops = [1000000]*graph.n
        self.safe_survival = [0.]*graph.n
        self.safe_dist, self.safe_next = self.multisource()
        self.safe = self.table(graph.safe, deposit=True)
        self.drop_tables = {}

    def multisource(self):
        """Backward multi-source Dijkstra, observed open edges and node risk."""
        dist, nxt, heap = [INF]*self.g.n, [-1]*self.g.n, []
        for s in self.g.safe:
            dist[s], nxt[s] = 0., s
            self.safe_hops[s], self.safe_survival[s] = 0, 1.
            heapq.heappush(heap, (0., s))
        while heap:
            self.budget.check()
            d, u = heapq.heappop(heap)
            if d != dist[u]:
                continue
            for v, e in self.g.adj[u]:
                if not self.f.open_edges[0][e] or not self.f.node_prob[0][u]:
                    continue
                nd = d+1.-self.f.risk*math.log(self.f.node_prob[0][u])
                if nd < dist[v]:
                    dist[v], nxt[v] = nd, u
                    self.safe_hops[v] = self.safe_hops[u]+1
                    self.safe_survival[v] = self.f.node_prob[0][u]*self.safe_survival[u]
                    heapq.heappush(heap, (nd, v))
        return dist, nxt

    def bank_route(self, offset, node):
        """Detailed prefix, then an explicitly estimated observed-map bank tail."""
        if offset < len(self.safe):
            route = self.safe[offset][node]
            if route[0] < INF:
                return route
        hops = self.safe_hops[node]
        if hops == 1000000:
            return BAD
        if offset+hops+1 <= self.f.horizon:
            # This route fits the detailed window but no timed bank route exists:
            # the obstruction is safety, not horizon truncation.
            return BAD
        current, survival = node, 1.
        for step in range(hops):
            nxt = self.safe_next[current]
            t = offset+step
            if t < self.f.horizon:
                edge = next((e for v, e in self.g.adj[current] if v == nxt), None)
                if (edge is None or not self.f.open_edges[t][edge]
                        or self.f.node_prob[t][nxt] <= 0):
                    return BAD
                survival *= self.f.node_prob[t][nxt]
            else:
                survival *= self.f.node_prob[0][nxt]
            current = nxt
        # safe_dist includes risk cost, so it must never be used as a tick count.
        return (self.safe_dist[node]+1., hops+1, survival, self.safe_next[node])

    def table(self, targets, deposit=False, ttl=1000000):
        # Cost, action ticks INCLUDING COLLECT/DEPOSIT, heuristic survival, next node.
        h, n = self.f.horizon, self.g.n
        table = [[BAD]*n for _ in range(h+1)]
        for t in range(h-1, -1, -1):
            self.budget.check()
            row, after = table[t], table[t+1]
            prob, opened = self.f.node_prob[t], self.f.open_edges[t]
            for u in range(n):
                if u % 128 == 0:
                    self.budget.check()
                if u in targets and (deposit or (t < ttl and prob[u] > 0)):
                    # Deposits bank before capture in the local engine.
                    p = 1. if deposit else prob[u]
                    row[u] = (1.-self.f.risk*math.log(p), 1, p, u)
                    continue
                best = BAD
                if prob[u] > 0 and after[u][0] < INF:
                    tail = after[u]
                    best = (1.+tail[0]-self.f.risk*math.log(prob[u]), 1+tail[1], prob[u]*tail[2], u)
                for v, e in self.g.adj[u]:
                    if not opened[e] or prob[v] <= 0 or after[v][0] == INF:
                        continue
                    tail = after[v]
                    cost = 1.+tail[0]-self.f.risk*math.log(prob[v])+self.f.edge_cost[t][e]
                    if cost < best[0]:
                        best = (cost, 1+tail[1], prob[v]*tail[2], v)
                row[u] = best
        return table

    def drop(self, node, ttl):
        if node not in self.drop_tables:
            self.drop_tables[node] = self.table({node}, ttl=ttl)
        return self.drop_tables[node]


def hungarian(reward, budget=None):
    """Maximum weight rectangular assignment, rows <= columns."""
    if not reward:
        return []
    n, m = len(reward), len(reward[0])
    u, v, p, way = [0.]*(n+1), [0.]*(m+1), [0]*(m+1), [0]*(m+1)
    for i in range(1, n+1):
        if budget:
            budget.check()
        p[0], j0 = i, 0
        best, used = [INF]*(m+1), [False]*(m+1)
        while True:
            used[j0] = True
            i0, delta, j1 = p[j0], INF, 0
            for j in range(1, m+1):
                if not used[j]:
                    cur = -reward[i0-1][j-1]-u[i0]-v[j]
                    if cur < best[j]:
                        best[j], way[j] = cur, j0
                    if best[j] < delta:
                        delta, j1 = best[j], j
            for j in range(m+1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    best[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if not j0:
                break
    result = [-1]*n
    for j in range(1, m+1):
        if p[j]:
            result[p[j]-1] = j-1
    return result


class Bot:
    def __init__(self, horizon=16, risk=3., chain=True, budget_seconds=.210):
        self.horizon, self.risk, self.chain = horizon, risk, chain
        self.budget_seconds = budget_seconds
        self.graph, self.signature = None, None
        self.tracker = Tracker()
        self.last_diagnostics = {}

    @staticmethod
    def fallback(state):
        nodes = {n['id']: n for n in state.get('graph_nodes', [])}
        cops = state.get('police_officers', [])
        adjacency = {n: [] for n in nodes}
        for e in state.get('graph_edges', []):
            if e['current_weight'] >= 0 and math.isfinite(e['current_weight']):
                if e['from'] in nodes and e['to'] in nodes:
                    adjacency[e['from']].append(e['to'])
                    adjacency[e['to']].append(e['from'])
        def clearance(nid):
            node = nodes[nid]
            return min((math.hypot(node['x']-p['x']-t*p['vx'], node['y']-p['y']-t*p['vy'])-p['radius']
                        for p in cops for t in (0, 1)), default=INF)
        clear = {n: clearance(n) for n in nodes}
        nxt = {}
        q = deque(n for n in nodes if nodes[n]['type'] == 'safehouse')
        for n in q:
            nxt[n] = n
        while q:
            n = q.popleft()
            for v in adjacency[n]:
                if v not in nxt and clear[n] > 0:
                    nxt[v] = n
                    q.append(v)
        result = []
        for r in state.get('my_runners', []):
            rid, here = r['id'], r.get('current_node')
            a = action(rid)
            if r.get('status') == 'STUNNED' or here not in nodes:
                result.append(a)
                continue
            node = nodes[here]
            if math.hypot(r.get('x', node['x'])-node['x'], r.get('y', node['y'])-node['y']) > 1e-3:
                result.append(a)
                continue
            if r['carrying_loot'] > 0 and node['type'] == 'safehouse':
                a = action(rid, 'DEPOSIT')
            elif clear[here] <= 0:
                target = max([here]+adjacency[here], key=lambda n: clear[n])
                if target != here:
                    a = action(rid, 'TRAVERSE', target)
            elif r['carrying_loot'] > 0 and here in nxt and nxt[here] != here:
                a = action(rid, 'TRAVERSE', nxt[here])
            result.append(a)
        return result

    def decide(self, state, started=None):
        started = time.perf_counter() if started is None else started
        fallback = self.fallback(state)
        self.incumbent = validate(state, fallback)
        self.last_diagnostics = {'fallback': False, 'incumbent_stage': 'generic'}
        try:
            budget = Budget(self.budget_seconds, started)
            budget.check()
            sig = (tuple((n['id'], n['x'], n['y'], n['type']) for n in state['graph_nodes']),
                   tuple((e['from'], e['to'], e.get('base_weight', 1.)) for e in state['graph_edges']))
            if sig != self.signature or state['tick'] <= self.tracker.last_tick:
                graph = Topology(state, budget)
                self.graph, self.signature, self.tracker = graph, sig, Tracker()
            g = self.graph
            self.tracker.observe(state, g)
            rem = max(0, 300-state['tick'])
            if not rem or not g.n:
                return fallback
            f = Forecast(g, state, self.tracker, min(self.horizon, rem), self.risk, budget)
            router = Router(g, f, budget)
            result = self.plan(state, router, f, rem, budget, fallback)
        except BudgetExpired:
            result = self.incumbent
            self.last_diagnostics['fallback'] = True
        result = validate(state, result)
        self.tracker.remember(state.get('my_runners', []), result)
        self.last_diagnostics['ms'] = (time.perf_counter()-started)*1000
        return result

    @staticmethod
    def tour_fits(total, remaining):
        # Short, fully accounted local tours need no artificial endgame lock.
        return total + (1 if total > 4 else 0) <= remaining

    def plan(self, state, router, forecast, rem, budget, fallback):
        g, h = self.graph, forecast.horizon
        drops = {}
        for d in state['active_money_drops']:
            node = g.index.get(d['node_id'])
            if node is not None and d['ttl_remaining'] > 0 and d['current_value'] > 0:
                drops.setdefault(node, d)  # one COLLECT, first matching drop
        runners = [r for r in state['my_runners'] if r['status'] != 'STUNNED'
                   and not self.tracker.mid_edge.get(r['id'], True)]
        ranked = set()
        for r in runners:
            u = g.index[r['current_node']]
            budget.check()
            g.precompute(u, budget)
            ranked.update(sorted(drops, key=lambda v: drops[v]['current_value']/(2.+g.hops[u][v]),
                                 reverse=True)[:12])
        if len(ranked) > 24:
            starts = [g.index[r['current_node']] for r in runners]
            ranked = set(sorted(ranked, key=lambda v: max(
                drops[v]['current_value']/(2.+g.hops[u][v]) for u in starts), reverse=True)[:24])
        targets = sorted(ranked)
        tables = {v: router.drop(v, drops[v]['ttl_remaining']) for v in targets}
        singles, private, contexts = [], [], []
        output = {a['runner_id']: a for a in fallback}
        for r in runners:
            budget.check()
            rid, u = r['id'], g.index[r['current_node']]
            bag, cap = r['carrying_loot'], r['max_capacity']
            lam = self.tracker.rates.get(rid, .01)
            carry_rate = {v: self.tracker.drop_carry_rate(d, lam) for v, d in drops.items()}
            direct = router.bank_route(0, u)
            td = direct[1]
            ud = (self.tracker.inventory_value(rid, bag, td-1, lam)*direct[2]
                  if td <= rem else 0.)
            direct_score = ud/td if td <= rem else 0.
            idle = output[rid]
            bank_action = self.route_action(rid, u, direct, 'DEPOSIT', g) if bag > 0 else idle
            if bag > 0 and direct[0] == INF:
                bank_action = idle
            private.append((direct_score, bank_action, None, ud))
            row = []
            for v in targets:
                first = tables[v][0][u]
                t1 = first[1]
                opt = (-1e9, idle, None, 0.)
                if t1 <= h:
                    a1 = t1-1
                    at_pickup = self.tracker.inventory_value(rid, bag, a1, lam) if a1 else bag
                    picked = min(max(0., cap-at_pickup),
                                 drops[v]['current_value']*math.exp(-drops[v]['leak_lambda']*a1))
                    after = router.bank_route(t1, v)
                    total = t1+after[1]
                    if self.tour_fits(total, rem) and picked > 1e-6:
                        cash = (self.tracker.inventory_value(rid, bag, total-1, lam)
                                +picked*math.exp(-carry_rate[v]*(total-1-a1)))
                        expected = cash*first[2]*after[2]
                        if expected > ud+1e-6:
                            opt = (expected/total, self.route_action(rid, u, first, 'COLLECT', g), None, expected)
                row.append(opt)
            singles.append(row)
            contexts.append((rid, u, bag, cap, lam, carry_rate, ud))

        # Publish a complete disjoint single-drop assignment before deeper work.
        options = [list(row) for row in singles]
        actions, assignments = self.assign_actions(state, runners, targets, options, singles,
                                                   private, forecast, budget, fallback)
        self.incumbent = validate(state, actions)
        self.last_diagnostics.update(incumbent_stage='single', assignments=assignments)
        if self.chain and runners:
            self.evaluate_chains(contexts, targets, tables, drops, router, rem, budget, options)
            actions, assignments = self.assign_actions(state, runners, targets, options, singles,
                                                       private, forecast, budget, fallback)
            self.incumbent = validate(state, actions)
            self.last_diagnostics.update(incumbent_stage='chain', assignments=assignments)
        return self.incumbent

    def evaluate_chains(self, contexts, targets, tables, drops, router, rem, budget, options):
        g, h = self.graph, router.f.horizon
        for i, (rid, u, bag, cap, lam, carry_rate, ud) in enumerate(contexts):
            for j, v in enumerate(targets):
                budget.check()
                first = tables[v][0][u]
                t1 = first[1]
                if t1 >= h:
                    continue
                a1 = t1-1
                at_first = self.tracker.inventory_value(rid, bag, a1, lam) if a1 else bag
                pick1 = min(max(0., cap-at_first),
                            drops[v]['current_value']*math.exp(-drops[v]['leak_lambda']*a1))
                if pick1 <= 1e-6:
                    continue
                for w in targets:
                    budget.check()
                    if w == v:
                        continue
                    second = tables[w][t1][v]
                    t2 = t1+second[1]
                    if t2 > h:
                        continue
                    a2 = t2-1
                    after = router.bank_route(t2, w)
                    total = t2+after[1]
                    if not self.tour_fits(total, rem):
                        continue
                    at_second = (self.tracker.inventory_value(rid, bag, a2, lam)
                                 +pick1*math.exp(-carry_rate[v]*(a2-a1)))
                    pick2 = min(max(0., cap-at_second),
                                drops[w]['current_value']*math.exp(-drops[w]['leak_lambda']*a2))
                    if pick2 <= 1e-6:
                        continue
                    cash = (self.tracker.inventory_value(rid, bag, total-1, lam)
                            +pick1*math.exp(-carry_rate[v]*(total-1-a1))
                            +pick2*math.exp(-carry_rate[w]*(total-1-a2)))
                    expected = cash*first[2]*second[2]*after[2]
                    score = expected/total
                    if expected > ud+1e-6 and score > options[i][j][0]:
                        options[i][j] = (score, self.route_action(rid, u, first, 'COLLECT', g), w, expected)

    def assign_actions(self, state, runners, targets, options, singles, private,
                       forecast, budget, fallback):
        g, h = self.graph, forecast.horizon
        assigned = []
        # Chains require two resources. Each conflict repair removes one chain.
        while runners:
            budget.check()
            rewards = [[o[0] for o in row]+[private[i][0] if i == j else -1e9
                        for j in range(len(runners))] for i, row in enumerate(options)]
            assigned = hungarian(rewards, budget)
            owners = {targets[j]: i for i, j in enumerate(assigned) if j < len(targets)}
            changed = False
            for i in sorted(range(len(runners)), key=lambda k: rewards[k][assigned[k]], reverse=True):
                j = assigned[i]
                if j >= len(targets):
                    continue
                secondary = options[i][j][2]
                if secondary is not None:
                    if secondary in owners and owners[secondary] != i:
                        options[i][j] = singles[i][j]
                        changed = True
                    else:
                        owners[secondary] = i
            if not changed:
                break
        output = {a['runner_id']: a for a in fallback}
        assignments = {}
        for i, r in enumerate(runners):
            budget.check()
            j = assigned[i]
            chosen = options[i][j] if j < len(targets) else private[i]
            a = chosen[1]
            u = g.index[r['current_node']]
            dest = g.index[a['target_node']] if a['action'] == 'TRAVERSE' else u
            if a['action'] != 'DEPOSIT' and (forecast.node_prob[0][dest] <= 0
                    or not forecast.viable_next(dest, 1)):
                candidates = [(u, None)]+[(v, e) for v, e in g.adj[u] if forecast.open_edges[0][e]]
                viable = [(v, e) for v, e in candidates if forecast.node_prob[0][v] > 0
                          and forecast.viable_next(v, 1)]
                if viable:
                    v, _ = max(viable, key=lambda ve: forecast.node_prob[0][ve[0]]*
                               forecast.node_prob[min(1, h)][ve[0]])
                    a = action(r['id']) if v == u else action(r['id'], 'TRAVERSE', g.ids[v])
                else:
                    a = output[r['id']]
            output[r['id']] = a
            assignments[r['id']] = (g.ids[targets[j]] if j < len(targets) else 'BANK',
                                     g.ids[chosen[2]] if chosen[2] is not None else None)
        return list(output.values()), assignments

    @staticmethod
    def route_action(rid, here, route, service, graph):
        if route[0] == INF:
            return action(rid)
        if route[1] == 1:
            return action(rid, service)
        return action(rid) if route[3] == here else action(rid, 'TRAVERSE', graph.ids[route[3]])


def validate(state, proposed):
    """Independent final protocol/legality gate."""
    nodes = {n['id']: n for n in state.get('graph_nodes', [])}
    edges = {(e['from'], e['to']) for e in state.get('graph_edges', [])
             if e.get('current_weight', -1) >= 0 and math.isfinite(e['current_weight'])}
    edges |= {(b, a) for a, b in list(edges)}
    drops = {d['node_id'] for d in state.get('active_money_drops', []) if d.get('ttl_remaining', 0) > 0}
    by_id = {a['runner_id']: a for a in proposed}
    result, collected = [], set()
    for r in state.get('my_runners', []):
        rid, here = r['id'], r.get('current_node')
        a = by_id.get(rid, action(rid))
        kind = a.get('action')
        legal = kind in ('HOLD', 'COLLECT', 'DEPOSIT', 'TRAVERSE')
        if kind == 'TRAVERSE':
            legal &= (here, a.get('target_node')) in edges
        elif kind == 'COLLECT':
            legal &= here in drops and here not in collected and r['carrying_loot'] < r['max_capacity']
            if legal:
                collected.add(here)
        elif kind == 'DEPOSIT':
            legal &= nodes.get(here, {}).get('type') == 'safehouse' and r['carrying_loot'] > 0
        if not legal or r.get('status') == 'STUNNED':
            a = action(rid)
        result.append(a)
    return result


def main():
    bot = Bot()
    for line in sys.stdin:
        started = time.perf_counter()
        state, result = {}, []
        try:
            state = json.loads(line)
            if not isinstance(state, dict):
                state = {}
                raise ValueError('state must be an object')
            result = validate(state, bot.decide(state, started))
        except Exception as error:
            print('bot fallback: '+type(error).__name__+': '+str(error)[:160], file=sys.stderr, flush=True)
            try:
                result = validate(state, Bot.fallback(state))
            except Exception:
                result = []
        try:
            print(json.dumps({'runner_actions': result}, separators=(',', ':'), allow_nan=False), flush=True)
        except BrokenPipeError:
            return


if __name__ == '__main__':
    main()
