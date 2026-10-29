#!/usr/bin/env python3
"""Reproducible benchmarks using the unchanged PracticeArena.step implementation.

In-process mode is for tuning; --process exercises real JSON pipes and flushing.
Both seat orders are tested unless --solo is selected. JSON includes raw matches.
"""
import argparse
import dataclasses
import hashlib
import importlib.util
import json
import pathlib
import statistics
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'practice_arena'))
sys.path.insert(0, str(ROOT / 'submission'))
from practice_arena import PracticeArena, BotProcess
from decay_arena import DecayPracticeArena
from my_bot import Bot, validate

CHAMPION_SOURCE = ROOT / 'submission/my_bot.py'

spec = importlib.util.spec_from_file_location('baseline', ROOT / 'sample_bot/python/basic_bot.py')
baseline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(baseline)


class LocalProcess:
    def __init__(self, bot):
        self.bot, self.alive = bot, True
        self.times, self.fallbacks = [], 0

    def ask(self, payload):
        start = time.perf_counter()
        state = json.loads(payload)
        if self.bot is None:
            actions = baseline.run_tick(state)
        else:
            actions = validate(state, self.bot.decide(state, start))
            self.fallbacks += int(self.bot.last_diagnostics.get('fallback', False))
        answer = json.dumps({'runner_actions': actions})
        seconds = time.perf_counter()-start
        self.times.append(seconds*1000)
        return answer, seconds

    def stop(self):
        pass


def match(seed, config, reverse=False, solo=False, process=False, label='default',
          carry_decay=0., carry_mode='global'):
    names = ['champion'] if solo else (['baseline', 'champion'] if reverse else ['champion', 'baseline'])
    commands = [[sys.executable, str(CHAMPION_SOURCE if name == 'champion'
                                   else ROOT/'sample_bot/python/basic_bot.py')] for name in names]
    arena = (DecayPracticeArena(commands, seed=seed, carry_lambda=carry_decay, carry_mode=carry_mode)
             if carry_decay or carry_mode == 'per-drop' else PracticeArena(commands, seed=seed))
    logs = ROOT / 'benchmarks/logs' / label
    logs.mkdir(parents=True, exist_ok=True)
    times = {i: [] for i in arena.runners}
    stunned = {i: 0 for i in arena.runners}
    invalid_events = {i: [] for i in arena.runners}
    apply_action = arena._apply_action
    def recorded_action(runner, stats, chosen):
        before = stats.invalid_actions
        present = any(d.node_id == runner.node for d in arena.drops)
        apply_action(runner, stats, chosen)
        if stats.invalid_actions > before:
            invalid_events[runner.id].append({'tick': arena.tick, 'action': chosen,
                                               'drop_present_when_applied': present})
    arena._apply_action = recorded_action
    for i, name in enumerate(names, 1):
        arena.bots[i] = (BotProcess(i, commands[i-1], str(logs / ('%s_%s_%s.log' % (seed, reverse, i))))
                         if process else LocalProcess(Bot(**config) if name == 'champion' else None))
    try:
        for _ in range(300):
            before = {i: st.total_response_ms for i, st in arena.stats.items()}
            arena.step()
            for i, runner in arena.runners.items():
                stunned[i] += runner.status == 'STUNNED'
                times[i].append(arena.stats[i].total_response_ms-before[i])
    finally:
        for proc in arena.bots.values():
            proc.stop()
            if process and hasattr(proc, 'proc'):
                proc.proc.wait(timeout=5)
                proc.proc.stdin.close()
                proc.proc.stdout.close()
    records = []
    for i, name in enumerate(names, 1):
        st = dataclasses.asdict(arena.stats[i])
        st.update(name=name, seed=seed, seat=i, unbanked=arena.runners[i].loot,
                  stunned_ticks=stunned[i], avg_ms=statistics.mean(times[i]),
                  p95_ms=sorted(times[i])[284],
                  invalid_events=invalid_events[i],
                  carry_loss=getattr(arena, 'carry_loss', {}).get(i, 0.),
                  watchdog_fallbacks=getattr(arena.bots[i], 'fallbacks', None))
        records.append(st)
    return records


def summarize(records):
    result = {}
    for name in sorted({r['name'] for r in records}):
        rows = [r for r in records if r['name'] == name]
        result[name] = {'matches': len(rows)}
        for key in ('score', 'captures', 'stunned_ticks', 'unbanked', 'invalid_actions', 'misses', 'avg_ms', 'p95_ms', 'carry_loss'):
            result[name][key] = statistics.mean(r[key] for r in rows)
        result[name]['max_ms'] = max(r['max_response_ms'] for r in rows)
        result[name]['disqualifications'] = sum(r['disqualified'] for r in rows)
        counts = [r['watchdog_fallbacks'] for r in rows]
        result[name]['watchdog_fallbacks'] = None if any(c is None for c in counts) else sum(counts)
    champion = [r for r in records if r['name'] == 'champion']
    paired = []
    for r in champion:
        opponents = [o for o in records if o['name'] == 'baseline' and o['seed'] == r['seed'] and o['seat'] != r['seat']]
        if opponents:
            paired.append(r['score']-opponents[0]['score'])
    if paired:
        result['paired'] = {'wins': sum(d > 0 for d in paired), 'ties': sum(d == 0 for d in paired),
                            'matches': len(paired), 'mean_margin': statistics.mean(paired)}
    return result


def main():
    global Bot, validate, CHAMPION_SOURCE
    parser = argparse.ArgumentParser()
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--runs', type=int, default=10)
    parser.add_argument('--process', action='store_true')
    parser.add_argument('--solo', action='store_true')
    parser.add_argument('--sweep', action='store_true')
    parser.add_argument('--output', default='benchmarks/results.json')
    parser.add_argument('--carry-decay', type=float, default=0., help='global carried rate; default 0 keeps stock arena')
    parser.add_argument('--carry-mode', choices=['global', 'per-drop'], default='global')
    parser.add_argument('--champion', default='submission/my_bot.py', help='source file to compare with the baseline')
    args = parser.parse_args()
    if args.carry_decay < 0:
        parser.error('--carry-decay must be nonnegative')
    CHAMPION_SOURCE = (ROOT/args.champion).resolve()
    if CHAMPION_SOURCE != (ROOT/'submission/my_bot.py').resolve():
        champion_spec = importlib.util.spec_from_file_location('champion_under_test', CHAMPION_SOURCE)
        champion_module = importlib.util.module_from_spec(champion_spec)
        champion_spec.loader.exec_module(champion_module)
        Bot, validate = champion_module.Bot, champion_module.validate
    configs = {'default': {}}
    if args.sweep:
        if args.process:
            parser.error('--sweep uses in-process parameter overrides; omit --process')
        configs = {'h16_r3': {'horizon': 16, 'risk': 3.},
                   'h24_r3': {'horizon': 24, 'risk': 3.},
                   'h24_r8': {'horizon': 24, 'risk': 8.},
                   'h28_r6': {'horizon': 28, 'risk': 6.},
                   'h24_nochain': {'horizon': 24, 'risk': 3., 'chain': False}}
    report = {'mode': 'subprocess' if args.process else 'in-process', 'solo': args.solo,
              'source_sha256': hashlib.sha256(CHAMPION_SOURCE.read_bytes()).hexdigest(),
              'champion_source': str(CHAMPION_SOURCE.relative_to(ROOT)),
              'carry_decay': args.carry_decay, 'carry_mode': args.carry_mode,
              'python_version': sys.version, 'platform': sys.platform,
              'ticks': 300, 'configs': {}}
    output = ROOT / args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    for label, config in configs.items():
        records = []
        for seed in range(args.seed, args.seed+args.runs):
            for reverse in ([False] if args.solo else [False, True]):
                rows = match(seed, config, reverse, args.solo, args.process, label,
                             args.carry_decay, args.carry_mode)
                records.extend(rows)
                print('%s seed=%s reverse=%s %s' % (label, seed, reverse,
                      ', '.join('%s=%.0f' % (r['name'], r['score']) for r in rows)), flush=True)
        report['configs'][label] = {'parameters': config, 'summary': summarize(records), 'matches': records}
        output.write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(report['configs'][label]['summary'], indent=2), flush=True)


if __name__ == '__main__':
    main()
