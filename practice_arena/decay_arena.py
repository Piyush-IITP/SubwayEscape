"""Explicit carried-decay test adapter; the reference arena is unchanged.

Cash leaks after actions/capture and before the next observation. DEPOSIT removes
inventory first, so the final deposit action itself incurs no leakage. Global
mode multiplies each bag by exp(-carry_lambda); per-drop mode decays confirmed
engine-owned lots using each collected drop's leak_lambda. These are test models,
not assertions about the hidden official engine.
"""
import math

from practice_arena import PracticeArena


class DecayPracticeArena(PracticeArena):
    def __init__(self, *args, carry_lambda=.02, carry_mode='global', **kwargs):
        if carry_lambda < 0 or not math.isfinite(carry_lambda):
            raise ValueError('carry_lambda must be finite and nonnegative')
        if carry_mode not in ('global', 'per-drop'):
            raise ValueError('unknown carried-decay mode')
        self.carry_lambda, self.carry_mode = carry_lambda, carry_mode
        self.inventory_lots, self.carry_loss = {}, {}
        super().__init__(*args, **kwargs)

    def _apply_action(self, runner, stats, chosen):
        before, collected = runner.loot, stats.collections
        drop = next((d for d in self.drops if d.node_id == runner.node), None)
        if self.carry_mode == 'per-drop' and runner.id not in self.inventory_lots and before > 0:
            self.inventory_lots[runner.id] = [(before, self.carry_lambda)]
        super()._apply_action(runner, stats, chosen)
        if self.carry_mode == 'per-drop':
            if stats.collections > collected and drop is not None:
                self.inventory_lots.setdefault(runner.id, []).append((runner.loot-before, drop.leak))
            elif chosen.get('action') == 'DEPOSIT' and runner.loot == 0:
                self.inventory_lots.pop(runner.id, None)

    def step(self):
        super().step()
        for rid, runner in self.runners.items():
            before = runner.loot
            if before <= 0:
                self.inventory_lots.pop(rid, None)
                continue
            if self.carry_mode == 'global':
                runner.loot *= math.exp(-self.carry_lambda)
            else:
                lots = self.inventory_lots.get(rid, [(before, self.carry_lambda)])
                advanced = [(amount*math.exp(-rate), rate) for amount, rate in lots]
                self.inventory_lots[rid] = advanced
                runner.loot = sum(amount for amount, _ in advanced)
            self.carry_loss[rid] = self.carry_loss.get(rid, 0.)+before-runner.loot
