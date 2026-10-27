"""Incremental, bounded projections of declared capabilities and analyzer artifacts."""
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from .indexer import discover, safe_file, digest, now, git, extract_profile, redact, _snapshot_core
from .intent_adapters import adapt, projected_description, VERSION as ADAPTER_VERSION
from .intent_query import VERSION as VOCAB_VERSION
from .intent_sources import declared_sources
from .intent_code import extract_project_code_intents
from .storage import connect

SOURCES = ('dsl-manifest.json', 'README.md', 'readme.md', 'SUMD.md', 'sumd.md',
           'docs/SUMD.md', 'docs/sumd.md', 'pyproject.toml',
           'package.json', 'project_schema.json', 'schema.json', 'intract-scan.json',
           'intract-report.json', 'reflex.analysis.json', 'reflex-report.json',
           'docs/usermanual.yaml', 'usermanual.yaml', '.governance/manifest.json',
           'projections.json', 'code2llm_output/projections.json',
           'todo2code-comparison.json', 'redup-intent.json')
SCHEMA = '''
CREATE TABLE IF NOT EXISTS intent_projects(
 id TEXT PRIMARY KEY, root TEXT NOT NULL, path TEXT NOT NULL, head TEXT,
 indexed_at TEXT NOT NULL, fingerprint TEXT NOT NULL, profile TEXT NOT NULL,
 coverage TEXT NOT NULL, quality TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS intent_records(
 id INTEGER PRIMARY KEY, project TEXT NOT NULL REFERENCES intent_projects(id) ON DELETE CASCADE,
 priority INTEGER NOT NULL, body TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS intent_record_project ON intent_records(project);
CREATE TABLE IF NOT EXISTS intent_terms(
 record_id INTEGER NOT NULL REFERENCES intent_records(id) ON DELETE CASCADE,
 term TEXT NOT NULL, PRIMARY KEY(term,record_id));
'''


def redact_values(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [redact_values(item) for item in value]
    if isinstance(value, dict):
        return {key: redact_values(item) for key, item in value.items()}
    return value


def acquire_intents(item, previous_fingerprint=None, snapshot=None):
    project, repo = item
    try:
        head, gaps = None, []
        if snapshot is not None and not getattr(snapshot, "errors", None):
            try:
                head = snapshot.head
                if head is None:
                    gaps.append('head_unavailable')
            except Exception:
                snapshot = None
        if snapshot is None:
            if (repo / '.git').exists():
                try:
                    head = git(repo, 'rev-parse', '--verify', 'HEAD', cap=256).decode().strip()
                except ValueError:
                    gaps.append('head_unavailable')
        extra, configuration, configuration_gaps = declared_sources(repo)
        gaps.extend(configuration_gaps)
        sources = {path: {'path': path, 'format': 'auto'} for path in SOURCES}
        for source in extra:
            sources[source['path']] = source
        docs, total = [], 0
        for source in sources.values():
            path = source['path']
            if not (repo / path).exists() and not (repo / path).is_symlink():
                if path not in SOURCES:
                    gaps.append(path + ':missing_source')
                continue
            if not safe_file(repo, path):
                gaps.append(path + ':unsafe_path')
                continue
            limit = 131072 if path.lower() == 'readme.md' else 4 * 1024 * 1024
            with (repo / path).open('rb') as stream:
                raw = stream.read(limit + 1)
            if len(raw) > limit or total + len(raw) > 8 * 1024 * 1024:
                gaps.append(path + ':byte_limit')
                continue
            total += len(raw)
            try:
                body = raw.decode('utf-8')
            except UnicodeError:
                gaps.append(path + ':invalid_utf8')
                continue
            docs.append({'path': path, 'body': body, 'digest': digest(raw), 'format': source['format']})
        has_schema = any(d['path'] in ('schema.json', 'project_schema.json') for d in docs)
        if not has_schema:
            try:
                code_schema = extract_project_code_intents(repo)
                if code_schema and code_schema.get('modules'):
                    code_body = json.dumps(code_schema)
                    code_digest = digest(code_body.encode('utf-8'))
                    docs.append({'path': 'code2schema.json', 'body': code_body, 'digest': code_digest, 'format': 'auto'})
            except Exception:
                pass
        coverage = {'sources': [{'path': d['path'], 'sha256': d['digest'], 'format': d['format']} for d in docs],
                    'gaps': gaps, 'bounded': True, 'runtime_verified': False,
                    'selection': 'fixed root artifact allowlist' if not extra else 'root artifacts plus explicitly declared sources', 'bytes': total}
        if configuration is not None:
            coverage['source_configuration'] = configuration
        fingerprint = digest(json.dumps([ADAPTER_VERSION, VOCAB_VERSION, head, coverage], sort_keys=True).encode())
        if fingerprint == previous_fingerprint:
            return {'id': project, 'indexed_at': now(), 'fingerprint': fingerprint, 'unchanged': True}
        records, quality = [], []
        for doc in docs:
            rows, events, errors = adapt(doc)
            records.extend(rows)
            quality.extend(events)
            gaps.extend(errors)
        profile = extract_profile(project, [{**d, 'body': redact(d['body'])} for d in docs], [])
        for fact in profile['facts']:
            if fact['key'] == 'description':
                doc = next(d for d in docs if d['path'] == fact['path'])
                row = projected_description(doc, fact['value'], 'package-description/v1', priority=4)
                if row:
                    records.append(row)
        if len(records) > 512:
            gaps.append('project_record_limit')
        return {'id': project, 'path': str(repo), 'head': head, 'indexed_at': now(),
                'fingerprint': fingerprint, 'profile': profile, 'coverage': coverage,
                'records': redact_values(records[:512]), 'quality': redact_values(quality[:512])}
    except (OSError, ValueError, TypeError, AttributeError, RecursionError, subprocess.TimeoutExpired):
        return {'id': project, 'error': 'intent_acquisition_failed'}


def index_intents(db_path, root, organizations=(), workers=4):
    if not isinstance(workers, int) or not 1 <= workers <= 16:
        raise ValueError('workers must be 1..16')
    start = time.perf_counter()
    root, projects = discover(root, organizations)
    summary = {'discovered': len(projects), 'indexed': 0, 'unchanged': 0, 'removed': 0, 'failed': []}
    db = connect(db_path, write=True)
    try:
        db.executescript(SCHEMA)
        prior = {row['id']: row['fingerprint'] for row in db.execute('SELECT id,fingerprint FROM intent_projects')}
        snapshots_by_id = {}
        core = _snapshot_core
        if core is not None and projects:
            try:
                roots = [str(repo) for _, repo in projects]
                snaps = core.snapshot_batch(roots, 10000, workers)
                for (pid, _), snap in zip(projects, snaps):
                    if snap is not None and not getattr(snap, "errors", None):
                        snapshots_by_id[pid] = snap
            except Exception:
                snapshots_by_id = {}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for result in pool.map(lambda item: acquire_intents(item, prior.get(item[0]), snapshots_by_id.get(item[0])), projects):
                previous = db.execute('SELECT root,fingerprint,coverage FROM intent_projects WHERE id=?', (result['id'],)).fetchone()
                if previous and previous['root'] != str(root):
                    raise ValueError('Project identity collision between roots; use separate databases')
                with db:
                    if 'error' in result:
                        summary['failed'].append(result)
                        if previous:
                            coverage = json.loads(previous['coverage'])
                            coverage['last_refresh_error'] = result['error']
                            db.execute('UPDATE intent_projects SET coverage=? WHERE id=?', (json.dumps(coverage), result['id']))
                    elif previous and previous['fingerprint'] == result['fingerprint']:
                        coverage = json.loads(previous['coverage'])
                        coverage.pop('last_refresh_error', None)
                        db.execute('UPDATE intent_projects SET indexed_at=?,coverage=? WHERE id=?',
                                   (result['indexed_at'], json.dumps(coverage), result['id']))
                        summary['unchanged'] += 1
                    else:
                        db.execute('DELETE FROM intent_projects WHERE id=?', (result['id'],))
                        db.execute('INSERT INTO intent_projects VALUES(?,?,?,?,?,?,?,?,?)',
                                   (result['id'], str(root), result['path'], result['head'], result['indexed_at'],
                                    result['fingerprint'], json.dumps(result['profile']), json.dumps(result['coverage']), json.dumps(result['quality'])))
                        for record in result['records']:
                            cursor = db.execute('INSERT INTO intent_records(project,priority,body) VALUES(?,?,?)',
                                                (result['id'], record['priority'], json.dumps(record)))
                            db.executemany('INSERT INTO intent_terms VALUES(?,?)',
                                           [(cursor.lastrowid, term) for term in set(record['capabilities'])])
                        summary['indexed'] += 1
        found = {p[0] for p in projects}
        with db:
            for row in db.execute('SELECT id FROM intent_projects WHERE root=?', (str(root),)).fetchall():
                if row['id'] not in found and (not organizations or row['id'].split('/')[0] in organizations):
                    db.execute('DELETE FROM intent_projects WHERE id=?', (row['id'],))
                    summary['removed'] += 1
        summary['records'] = db.execute('SELECT count(*) FROM intent_records').fetchone()[0]
        summary['elapsed_seconds'] = round(time.perf_counter() - start, 3)
        return summary
    finally:
        db.close()
