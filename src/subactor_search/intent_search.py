"""Typed retrieval over evidence records, independent of the full-text index."""
import json
import time
from pathlib import Path

from .intent_query import compile_intent, lexical_terms
from .query import fold
from .storage import connect


def search_intents(db_path, text, mode='auto'):
    start = time.perf_counter()
    query = compile_intent(text, mode)
    db = connect(db_path)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='intent_terms'").fetchone():
            raise ValueError('Brak indeksu intencji. Uruchom: subactor-search index-intents')
        terms = lexical_terms(query.text)
        if terms:
            def lexical_match(body):
                folded_body = fold(body)
                if not all(term in folded_body for term in terms):
                    return 0
                record = json.loads(body)
                words = set(lexical_terms(record.get('description', '') + ' ' + record.get('operation_uri', '')))
                return int(all(term in words for term in terms))
            db.create_function('intent_lexical_match', 1, lexical_match, deterministic=True)
        placeholders = ','.join('?' for _ in query.capabilities)
        params = [*query.capabilities, query.project, query.org + '/*', len(query.capabilities)]
        # All required capabilities and filters must be supported by the same record.
        sql = f'''WITH matched AS (
          SELECT c.id FROM intent_terms t JOIN intent_records c ON c.id=t.record_id
          WHERE t.term IN ({placeholders}) AND c.project GLOB ? AND c.project GLOB ?
          GROUP BY c.id HAVING count(DISTINCT t.term)=?
        ) SELECT c.body,c.priority,p.* FROM matched m JOIN intent_records c ON c.id=m.id
          JOIN intent_projects p ON p.id=c.project WHERE 1=1'''
        if not query.capabilities:
            sql = '''SELECT c.body,c.priority,p.* FROM intent_records c
              JOIN intent_projects p ON p.id=c.project WHERE c.project GLOB ? AND c.project GLOB ?'''
            params = [query.project, query.org + '/*']
        if terms:
            sql += ' AND intent_lexical_match(c.body)=1'
        if query.domain:
            sql += " AND json_extract(c.body, '$.domain') GLOB ?"
            params.append(query.domain)
        for field, value in [('inputs', query.input), ('outputs', query.output), ('effects', query.effect)]:
            if value:
                # I/O types projected from the vocabulary stay explicitly marked as inferred.
                paths = [field] if field == 'effects' or query.io == 'declared' else [field, 'inferred_' + field]
                sql += ' AND (' + ' OR '.join(
                    f"EXISTS(SELECT 1 FROM json_each(c.body,'$.{path}') WHERE value=?)" for path in paths) + ')'
                params.extend([value] * len(paths))
        sql += ' ORDER BY c.priority DESC,p.id,c.id'
        results, seen = [], set()
        for row in db.execute(sql, params):
            record = json.loads(row['body'])
            identity = (row['id'], record.get('operation_uri', '')) if terms else row['id']
            if identity in seen:
                continue
            seen.add(identity)
            ev = record['evidence']
            ev['uri'] = (Path(row['path']) / ev['path']).as_uri() + '#L' + str(ev['line_start'])
            quality = []
            for event in json.loads(row['quality']):
                if event['repository'] == row['id']:
                    quality.append({**event, 'head_matches': bool(row['head'] and event.get('head_sha') == row['head'])})
            results.append({'project': row['id'], 'head': row['head'], 'indexed_at': row['indexed_at'],
                            'match': record, 'profile': json.loads(row['profile']),
                            'coverage': json.loads(row['coverage']), 'quality': quality})
            if len(results) >= query.limit:
                break
        return {'schema': 'subactor.search/intent-result/v1', 'status': 'ok' if results else 'no_evidence',
                'retrieval': {'basis': ('capability_and_lexical_tokens' if query.capabilities else 'lexical_tokens')
                              if terms else ('capability_conjunction' if query.capabilities else 'domain_filter'),
                              'terms': list(terms), 'semantic_equivalence_verified': False},
                'dsl': query.dsl(), 'uri': query.uri(), 'query': query.to_dict(), 'results': results,
                'elapsed_ms': round((time.perf_counter() - start) * 1000, 3),
                'limitations': ['Snapshot of declared capabilities and analyzer reports; runtime behavior is unverified.',
                                'Controlled PL/EN vocabulary; inferred I/O kinds are labeled separately.',
                                'Lexical matches are exact normalized tokens, not paraphrase or conversion-direction proof.',
                                'Reflex events are advisory and do not affect ranking.']}
    finally:
        db.close()


def format_toon(result: dict) -> str:
    """Format intent result into Token-Oriented Object Notation (TOON) for LLMs."""
    results = result.get("results", [])
    status = result.get("status", "unknown")
    lines = [f"# toon: subactor.search/intent-result/v1 | status: {status} | count: {len(results)}"]
    if result.get("dsl"):
        lines.append(f"Q: {result['dsl']}")
    lines.append(f"R[{len(results)}]:")
    for hit in results:
        m = hit.get("match", {})
        ev = m.get("evidence", {})
        caps = ",".join(m.get("capabilities", [])) or "-"
        lines.append(f"  - P: {hit.get('project', '')}")
        lines.append(f"    C: {caps}")
        if m.get("domain"):
            lines.append(f"    O: {m['domain']}")
        desc = m.get("description", "").replace("\n", " ").strip()
        lines.append(f"    D: {desc}")
        lines.append(f"    E: {ev.get('path', '')}#L{ev.get('line_start', 1)} | sha256:{ev.get('sha256', '')[:16]}...")
    return "\n".join(lines)

