"""Compare the legacy and indexed intent-evidence adapters on bounded reports."""

import argparse
import hashlib
import hashlib
import json
import platform
import statistics
import subprocess
import time
import types
from pathlib import Path
from unittest.mock import patch

from subactor_search import intent_adapters


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def document(count, repeated):
    rows = [{'file': 'src/module.py', 'line': i + 1, 'scope': 'function',
             'intent': 'search.capability_' + str(i % 8 if repeated else i)}
            for i in range(count)]
    return {'path': 'intract-scan.json', 'digest': 'fixture-sha256',
            'body': json.dumps(rows, ensure_ascii=False, indent=2)}


def project(module, source):
    doc = dict(source)
    records, quality, gaps = module.adapt(doc)
    return {'records': records, 'quality': quality, 'gaps': gaps}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-ref', required=True)
    parser.add_argument('--rounds', type=int, default=7)
    args = parser.parse_args()
    if not 1 <= args.rounds <= 100:
        parser.error('rounds must be 1..100')
    root = Path(__file__).resolve().parents[1]

    def git(*values):
        return subprocess.check_output(['git', '-C', str(root), *values], text=True).strip()

    base = git('rev-parse', '--verify', '--end-of-options', args.baseline_ref + '^{commit}')
    changed = git('diff', '--name-only', base, '--', 'src/subactor_search').splitlines()
    if any(path != 'src/subactor_search/intent_adapters.py' for path in changed):
        parser.error('baseline must have identical query and indexing dependencies')
    baseline = types.ModuleType('subactor_search.benchmark_baseline')
    baseline.__package__ = 'subactor_search'
    exec(compile(git('show', base + ':src/subactor_search/intent_adapters.py'),
                 '<baseline-intent-adapters>', 'exec'), baseline.__dict__)
    report = {'schema': 'subactor.search/intent-evidence-benchmark/v1', 'baseline': base,
              'candidate_head': git('rev-parse', 'HEAD'), 'python': platform.python_version(),
              'candidate_adapter_sha256': hashlib.sha256(
                  (root / 'src/subactor_search/intent_adapters.py').read_bytes()).hexdigest(),
              'rounds': args.rounds,
              'method': 'paired in-process adapter calls, alternating order, fresh document dict each round',
              'cases': []}
    variants = [('baseline', baseline), ('candidate', intent_adapters)]
    for count in (128, 256, 512):
        for repeated in (True, False):
            source = document(count, repeated)
            expected = project(baseline, source)
            actual = project(intent_adapters, source)
            parity = digest(expected) == digest(actual)
            timings = {name: [] for name, _ in variants}
            index_builds = {'baseline': [], 'candidate': []}
            for round_number in range(args.rounds):
                for name, module in variants[::1 if round_number % 2 == 0 else -1]:
                    start = time.perf_counter()
                    if name == 'candidate':
                        with patch.object(module, 'DocumentLines', wraps=module.DocumentLines) as build:
                            result = project(module, source)
                        index_builds[name].append(build.call_count)
                    else:
                        result = project(module, source)
                        index_builds[name].append(len(result['records']) + len(result['quality']))
                    timings[name].append((time.perf_counter() - start) * 1000)
                    parity &= digest(result) == digest(expected)
            medians = {name: statistics.median(values) for name, values in timings.items()}
            report['cases'].append({'records': count, 'repeated_descriptions': repeated,
                                    'ms': timings, 'median_ms': medians,
                                    'speedup': medians['baseline'] / medians['candidate'],
                                    'line_index_builds_per_round': index_builds,
                                    'baseline_legacy_line_splits_per_round': [count] * args.rounds,
                                    'candidate_line_splits_per_round': index_builds['candidate'],
                                    'parity': parity, 'output_sha256': digest(actual)})
    report['all_parity'] = all(case['parity'] for case in report['cases'])
    print(json.dumps(report, indent=2))
    return 0 if report['all_parity'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
