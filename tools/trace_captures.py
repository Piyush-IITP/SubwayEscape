"""Record observations/actions preceding captures using the unchanged arena."""
import argparse
import importlib.util
import json
import pathlib
import sys
import time
from collections import deque

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'practice_arena'))
from practice_arena import PracticeArena


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--bot', default='benchmarks/review/bot_before.py')
    parser.add_argument('--seeds', type=int, nargs='+', default=[204, 205])
    parser.add_argument('--output', default='benchmarks/review/captures_before.json')
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location('traced_bot', ROOT/args.bot)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    records = []
    for seed in args.seeds:
        history = deque(maxlen=5)
        bot = module.Bot()
        class Process:
            alive = True
            def ask(self, payload):
                start = time.perf_counter()
                state = json.loads(payload)
                actions = module.validate(state, bot.decide(state))
                history.append({'state': state, 'actions': actions})
                return json.dumps({'runner_actions': actions}), time.perf_counter()-start
        arena = PracticeArena([['unused']], seed=seed)
        arena.bots = {1: Process()}
        for _ in range(300):
            count = arena.stats[1].captures
            arena.step()
            if arena.stats[1].captures > count:
                records.append({'seed': seed, 'tick': arena.tick-1, 'history': list(history)})
                print('capture seed=%s tick=%s' % (seed, arena.tick-1), flush=True)
    (ROOT/args.output).write_text(json.dumps(records, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
