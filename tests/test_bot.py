import copy
import itertools
import json
import math
import pathlib
import random
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'submission'))
sys.path.insert(0, str(ROOT / 'practice_arena'))
from my_bot import Bot, Budget, Forecast, Router, Topology, Tracker, action, hungarian, validate
from practice_arena import PracticeArena, Node, Edge, Runner, Drop, Cop


def world(here=20, bag=0., tick=0):
    nodes = [{'id': 10, 'x': 0., 'y': 0., 'type': 'safehouse'},
             {'id': 20, 'x': 100., 'y': 0., 'type': 'junction'},
             {'id': 30, 'x': 200., 'y': 0., 'type': 'money_spot'}]
    n = next(n for n in nodes if n['id'] == here)
    return {'tick': tick, 'graph_nodes': nodes,
            'graph_edges': [{'from': 10, 'to': 20, 'base_weight': 100., 'current_weight': 100.},
                            {'from': 20, 'to': 30, 'base_weight': 100., 'current_weight': 100.}],
            'my_runners': [{'id': 7, 'current_node': here, 'x': n['x'], 'y': n['y'],
                            'carrying_loot': bag, 'max_capacity': 500., 'status': 'ACTIVE',
                            'stun_ticks_remaining': 0}],
            'active_money_drops': [{'drop_id': 1, 'node_id': 30, 'target_safehouse_node': 10,
                                   'current_value': 400., 'leak_lambda': .01, 'ttl_remaining': 30}],
            'police_officers': []}


class BotTests(unittest.TestCase):
    def decide(self, state, **kwargs):
        return validate(state, Bot(**kwargs).decide(state))

    def test_weight_is_not_duration(self):
        s = world(tick=295)
        self.assertEqual(self.decide(s)[0], action(7, 'TRAVERSE', 30))

    def test_last_action_deposit(self):
        self.assertEqual(self.decide(world(10, 500, 299))[0], action(7, 'DEPOSIT'))

    def test_exact_endgame_pickup_boundary(self):
        s = world(30, tick=296)  # collect, move, move, deposit
        self.assertEqual(self.decide(s)[0]['action'], 'COLLECT')
        s['tick'] = 297
        self.assertNotEqual(self.decide(s)[0]['action'], 'COLLECT')

    def test_ttl_one_now_but_not_after_travel(self):
        s = world(30)
        s['active_money_drops'][0]['ttl_remaining'] = 1
        self.assertEqual(self.decide(s)[0]['action'], 'COLLECT')
        s = world()
        s['active_money_drops'][0]['ttl_remaining'] = 1
        self.assertEqual(self.decide(s)[0]['action'], 'HOLD')

    def test_capacity_and_large_bag_detour(self):
        s = world(bag=490)
        s['active_money_drops'][0]['current_value'] = 10
        self.assertEqual(self.decide(s)[0], action(7, 'TRAVERSE', 10))
        s = world(30, 500)
        self.assertNotEqual(self.decide(s)[0]['action'], 'COLLECT')

    def test_any_safehouse(self):
        s = world(30, 300)
        s['graph_nodes'][2]['type'] = 'safehouse'
        self.assertEqual(self.decide(s)[0], action(7, 'DEPOSIT'))

    def test_blocked_disconnected_stunned_empty(self):
        s = world()
        for e in s['graph_edges']:
            e['current_weight'] = -1
        self.assertEqual(self.decide(s)[0]['action'], 'HOLD')
        s['my_runners'][0]['status'] = 'STUNNED'
        self.assertEqual(self.decide(s)[0]['action'], 'HOLD')
        s['my_runners'] = []
        self.assertEqual(self.decide(s), [])

    def test_no_safehouse_no_futile_pickup(self):
        s = world(30)
        s['graph_nodes'][0]['type'] = 'junction'
        self.assertNotEqual(self.decide(s)[0]['action'], 'COLLECT')

    def test_mid_edge_unsupported_holds(self):
        s = world()
        s['my_runners'][0]['x'] = 110
        self.assertEqual(self.decide(s)[0]['action'], 'HOLD')

    def test_watchdog_fallback_banks(self):
        s = world(bag=100)
        bot = Bot(budget_seconds=0.)
        self.assertEqual(bot.decide(s)[0], action(7, 'TRAVERSE', 10))
        self.assertTrue(bot.last_diagnostics['fallback'])

    def test_empirical_decay_and_capture_exclusion(self):
        s = world(bag=100)
        g, tracker = Topology(s, Budget()), Tracker()
        tracker.observe(s, g)
        tracker.remember(s['my_runners'], [action(7)])
        s['tick'] += 1
        s['my_runners'][0]['carrying_loot'] = 100*math.exp(-.02)
        tracker.observe(s, g)
        self.assertAlmostEqual(tracker.rates[7], .02)
        tracker.remember(s['my_runners'], [action(7)])
        s['tick'] += 1
        s['my_runners'][0]['carrying_loot'] = 0
        s['my_runners'][0]['status'] = 'STUNNED'
        tracker.observe(s, g)
        self.assertNotIn(7, tracker.rates)  # empty/captured bag has no retained rate

    def test_collect_blends_capacity_limited_drop_rate(self):
        s = world(30, 400)
        s['active_money_drops'][0]['leak_lambda'] = .03
        tracker = Tracker()
        tracker.observe(s, Topology(s, Budget()))
        tracker.carry_decay_observed = True
        tracker.rates[7] = .01
        tracker.remember(s['my_runners'], [action(7, 'COLLECT')])
        self.assertAlmostEqual(tracker.rates[7], (400*.01+100*.03)/500)

    def test_first_collect_initializes_rate_even_with_empty_old_bag(self):
        s = world(30)
        s['active_money_drops'][0]['leak_lambda'] = .03
        tracker = Tracker()
        tracker.observe(s, Topology(s, Budget()))
        tracker.carry_decay_observed = True
        tracker.remember(s['my_runners'], [action(7, 'COLLECT')])
        self.assertEqual(tracker.rates[7], .03)

    def test_failed_collect_restores_previous_rate(self):
        s = world(30, 100)
        g, tracker = Topology(s, Budget()), Tracker()
        tracker.observe(s, g)
        tracker.carry_decay_observed = True
        tracker.rates[7] = .01
        tracker.remember(s['my_runners'], [action(7, 'COLLECT')])
        s['tick'] += 1
        tracker.observe(s, g)
        self.assertEqual(tracker.rates[7], .01)

    def test_ground_leak_does_not_prove_carried_leak(self):
        tracker = Tracker()
        drop = world()['active_money_drops'][0]
        self.assertEqual(tracker.drop_carry_rate(drop, 0.), 0.)
        self.assertEqual(tracker.drop_carry_rate(drop, .02), .02)
        tracker.carry_decay_observed = True
        self.assertEqual(tracker.drop_carry_rate(drop, .02), drop['leak_lambda'])



    def test_multiple_drops_price_first_collectable_drop(self):
        s = world(30, 100)
        s['active_money_drops'][0]['current_value'] = 1
        s['active_money_drops'].append(dict(s['active_money_drops'][0], drop_id=2, current_value=400))
        self.assertEqual(self.decide(s)[0], action(7, 'TRAVERSE', 20))

    def test_new_drop_has_its_own_carry_prior(self):
        s = world()
        s['graph_nodes'].append({'id': 40, 'x': 100., 'y': 100., 'type': 'money_spot'})
        s['graph_edges'].append({'from': 20, 'to': 40, 'base_weight': 100., 'current_weight': 100.})
        # Equal value at arrival, so only post-collection leakage breaks the tie.
        s['active_money_drops'][0].update(current_value=100*math.exp(.2), leak_lambda=.2)
        s['active_money_drops'].append(dict(s['active_money_drops'][0], drop_id=2, node_id=40,
                                           current_value=100*math.exp(.001), leak_lambda=.001))
        bot = Bot(chain=False)
        bot.decide(s)  # initialize topology/tracker with the original unknown-rate prior
        bot.tracker.carry_decay_observed = True
        s['tick'] += 1
        self.assertEqual(bot.decide(s)[0], action(7, 'TRAVERSE', 40))

    def test_speed_buffer_preserves_observed_legality(self):
        s = world()
        s['police_officers'] = [{'id': 1, 'x': 50., 'y': 16., 'vx': 2., 'vy': 0., 'radius': 15.}]
        budget = Budget()
        g = Topology(s, budget)
        f = Forecast(g, s, Tracker(), 3, 3., budget)
        self.assertTrue(f.open_edges[0][0])
        self.assertFalse(f.open_edges[2][0])

    def test_hungarian_against_exhaustive_optimum(self):
        rng = random.Random(17)
        for n in range(1, 5):
            for _ in range(12):
                rewards = [[rng.randrange(-5, 20) for _ in range(n+2)] for _ in range(n)]
                selected = hungarian(rewards)
                optimum = max(sum(rewards[i][j] for i, j in enumerate(cols))
                              for cols in itertools.permutations(range(n+2), n))
                self.assertEqual(sum(rewards[i][j] for i, j in enumerate(selected)), optimum)

    def test_friendly_targets_disjoint(self):
        s = world()
        s['my_runners'].append(dict(s['my_runners'][0], id=8))
        bot = Bot()
        actions = bot.decide(s)
        assignments = bot.last_diagnostics['assignments']
        self.assertEqual(sum(v[0] == 30 for v in assignments.values()), 1)
        self.assertEqual(len(actions), 2)

    def test_chain_reservations_never_overlap(self):
        s = world()
        s['graph_nodes'].append({'id': 40, 'x': 200., 'y': 100., 'type': 'money_spot'})
        s['graph_edges'].append({'from': 30, 'to': 40, 'base_weight': 100., 'current_weight': 100.})
        s['active_money_drops'][0]['current_value'] = 100.
        s['active_money_drops'].append(dict(s['active_money_drops'][0], drop_id=2, node_id=40))
        s['my_runners'].append(dict(s['my_runners'][0], id=8))
        bot = Bot()
        bot.decide(s)
        reserved = [node for pair in bot.last_diagnostics['assignments'].values()
                    for node in pair if isinstance(node, int)]
        self.assertEqual(len(reserved), len(set(reserved)))

    def test_long_route_uses_multisource_fallback(self):
        s = world(30, 100)
        self.assertEqual(self.decide(s, horizon=2)[0], action(7, 'TRAVERSE', 20))

    def test_unknown_closed_track_stays_closed(self):
        s = world()
        s['graph_edges'][1]['current_weight'] = -1
        budget = Budget()
        g = Topology(s, budget)
        forecast = Forecast(g, s, Tracker(), 12, 6., budget)
        self.assertTrue(all(not row[1] for row in forecast.open_edges))

    def test_no_decay_measurement_reaches_exact_zero(self):
        s = world(bag=100)
        tracker = Tracker()
        g = Topology(s, Budget())
        tracker.observe(s, g)
        tracker.remember(s['my_runners'], [action(7)])
        s['tick'] += 1
        tracker.observe(s, g)
        self.assertEqual(tracker.rates[7], 0.)

    def test_duplicate_node_collection_gate(self):
        s = world(30)
        s['my_runners'].append(dict(s['my_runners'][0], id=8))
        actions = validate(s, [action(7, 'COLLECT'), action(8, 'COLLECT')])
        self.assertEqual(sum(a['action'] == 'COLLECT' for a in actions), 1)

    def test_wait_for_temporarily_blocked_edge(self):
        s = world()
        s['graph_edges'][1]['current_weight'] = -1
        s['police_officers'] = [{'id': 1, 'x': 150., 'y': 0., 'vx': 0., 'vy': 30., 'radius': 15.}]
        budget = Budget()
        g = Topology(s, budget)
        f = Forecast(g, s, Tracker(), 12, 6., budget)
        route = Router(g, f, budget).drop(g.index[30], 30)[0][g.index[20]]
        self.assertEqual(route[3], g.index[20])  # HOLD then traverse then collect
        self.assertEqual(route[1], 3)

    def test_capture_timing_current_police(self):
        s = world(30)
        s['police_officers'] = [{'id': 1, 'x': 200., 'y': 0., 'vx': 0., 'vy': 100., 'radius': 15.}]
        s['graph_edges'][1]['current_weight'] = -1
        self.assertNotEqual(self.decide(s)[0]['action'], 'COLLECT')

    def test_stream_recovers_after_malformed_json(self):
        proc = subprocess.run([sys.executable, str(ROOT/'submission/my_bot.py')],
                              input='bad json\n'+json.dumps(world())+'\n',
                              text=True, capture_output=True, timeout=5)
        self.assertEqual(proc.returncode, 0)
        rows = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]['runner_actions'][0]['action'], 'TRAVERSE')


class PracticeOracleTests(unittest.TestCase):
    def setUp(self):
        self.a = PracticeArena([['unused']], seed=1)
        self.a.nodes = {1: Node(1, 0, 0, 'safehouse'), 2: Node(2, 100, 0, 'money_spot')}
        self.a.edges = [Edge(1, 2, 100, 100)]
        self.a.runners = {1: Runner(1, 1, 0, 0)}
        self.a.cops = []
        self.a.drops = []
        self.a._spawn_one_drop = lambda: False

    def test_one_tick_hop_even_high_weight(self):
        a = self.a
        a.edges[0].current_weight = 100000
        a._apply_action(a.runners[1], a.stats[1], action(1, 'TRAVERSE', 2))
        self.assertEqual(a.runners[1].node, 2)

    def test_exact_weight_formula(self):
        a = self.a
        a.cops = [Cop(1, 50, 37.5)]
        a._update_edge_weights()
        self.assertAlmostEqual(a.edges[0].current_weight, 115.)
        a.cops[0].y = 15
        a._update_edge_weights()
        self.assertTrue(math.isinf(a.edges[0].current_weight))

    def test_one_drop_overflow_discard(self):
        a = self.a
        a.runners[1] = Runner(1, 2, 100, 0, loot=490)
        a.drops = [Drop(1, 2, 1, 100, .01, 5, 0), Drop(2, 2, 1, 200, .01, 5, 0)]
        a._apply_action(a.runners[1], a.stats[1], action(1, 'COLLECT'))
        self.assertEqual(a.runners[1].loot, 500)
        self.assertEqual([d.drop_id for d in a.drops], [2])

    def test_no_carry_decay_no_cleanup_floor_ttl_one(self):
        a = self.a
        a.runners[1].loot = 100
        a.drops = [Drop(1, 2, 1, 1e-100, .02, 2, 0)]
        a.step()
        self.assertEqual(a.runners[1].loot, 100)
        self.assertEqual(len(a.drops), 1)
        a.step()
        self.assertEqual(a.drops, [])

    def test_stun_recovery_and_recapture(self):
        a = self.a
        a.cops = [Cop(1, 0, 0, speed=0, goal_x=10, goal_y=10)]
        a.step()
        self.assertEqual(a.runners[1].stun_left, 3)
        a.step()
        self.assertEqual(a.runners[1].stun_left, 3)
        self.assertEqual(a.stats[1].captures, 1)
        a.cops = []
        a.step()
        self.assertEqual(a.runners[1].status, 'STUNNED')
        a.step()
        self.assertEqual(a.runners[1].status, 'STUNNED')
        a.step()
        self.assertEqual(a.runners[1].status, 'ACTIVE')


if __name__ == '__main__':
    unittest.main()
