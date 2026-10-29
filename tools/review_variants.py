"""Small controlled ablations; final verification still uses real subprocesses."""
import argparse
import hashlib
import importlib.util
import json
import pathlib

import benchmark_bot as bench

ROOT = pathlib.Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT/path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--variants', nargs='+', default=['decay_only', 'decay_safety', 'safety_only'])
    parser.add_argument('--head-seeds', nargs='*', type=int, default=[101, 102])
    parser.add_argument('--solo-seeds', nargs='*', type=int, default=[201, 205])
    parser.add_argument('--output', default='benchmarks/review/ablations.json')
    parser.add_argument('--candidate', default='benchmarks/review/bot_candidate.py')
    args = parser.parse_args()
    report = {'candidate_sha256': hashlib.sha256((ROOT/args.candidate).read_bytes()).hexdigest(),
              'mode': 'in-process ablation', 'variants': {}}
    for variant in args.variants:
        new = load('new_'+variant, args.candidate)
        old = load('old_'+variant, 'benchmarks/review/bot_before.py')
        if variant == 'decay_only':
            new.TURN_BUFFER, new.EDGE_RISK_WEIGHT, new.OPPONENT_DISCOUNT = 0., .02, 1.
            bench.Bot = new.Bot
        elif variant == 'decay_safety':
            new.OPPONENT_DISCOUNT = 1.
            bench.Bot = new.Bot
        elif variant == 'safety_only':
            old.Forecast = new.Forecast
            bench.Bot = old.Bot
        else:
            raise ValueError(variant)
        result = {}
        for solo, seeds in [(False, args.head_seeds), (True, args.solo_seeds)]:
            rows = []
            for seed in seeds:
                for reverse in ([False] if solo else [False, True]):
                    matches = bench.match(seed, {}, reverse, solo, False, 'review_'+variant)
                    rows.extend(matches)
                    print(variant, 'solo='+str(solo), seed, reverse,
                          [(r['name'], round(r['score']), r['captures']) for r in matches], flush=True)
            result['solo' if solo else 'head'] = {'summary': bench.summarize(rows), 'matches': rows}
        report['variants'][variant] = result
        (ROOT/args.output).write_text(json.dumps(report, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
