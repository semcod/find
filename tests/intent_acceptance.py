"""Reproducible real-fleet demo; uses a fresh private database unless --db is given."""
import argparse
import hashlib
import json
import statistics
import tempfile
from pathlib import Path

from subactor_search.intent_index import index_intents
from subactor_search.intent_search import search_intents

EXAMPLES = [
    ('Znajdź projekt do przetwarzania opisu na DSL', 'autogrammar/nlp2dsl'),
    ('Z kodu Pythona chcę wydobyć kontrakty API i graf wywołań', 'autogrammar/code2schema'),
    ('Szukam narzędzia wykrywającego powtarzające się błędy agentów', 'subactor/reflex'),
]


def demonstrate(root, db):
    summary = index_intents(db, root, ['autogrammar', 'subactor', 'semcod'])
    if summary['failed']:
        raise AssertionError(summary['failed'])
    examples = []
    for query, expected in EXAMPLES:
        result = search_intents(db, query)
        projects = [r['project'] for r in result['results']]
        assert expected in projects, (query, projects, expected)
        hit = result['results'][projects.index(expected)]
        ev = hit['match']['evidence']
        assert hashlib.sha256((root / expected / ev['path']).read_bytes()).hexdigest() == ev['sha256']
        times = [search_intents(db, query)['elapsed_ms'] for _ in range(10)]
        examples.append({'query':query, 'dsl':result['dsl'], 'expected':expected,
                         'rank':projects.index(expected)+1, 'returned':projects,
                         'cold_process_first_ms':result['elapsed_ms'], 'warm_median_ms':statistics.median(times),
                         'warm_max_ms':max(times), 'evidence':ev, 'hash_verified':True})
    return {'schema':'subactor.search/intent-acceptance/v1','index':summary,
            'method':'One process, new SQLite connections per query, 10 repeated queries; filesystem cache uncontrolled.',
            'examples':examples, 'incremental':index_intents(db, root, ['autogrammar', 'subactor', 'semcod'])}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=Path.home() / 'github')
    parser.add_argument('--db', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='intent-acceptance-') as temp:
        print(json.dumps(demonstrate(args.root.expanduser().resolve(), args.db or Path(temp)/'index.sqlite'), ensure_ascii=False, indent=2))
