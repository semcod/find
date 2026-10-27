import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen
from urllib.parse import urlencode
from contextlib import redirect_stdout
from io import StringIO

from subactor_search.__main__ import main, make_server
from subactor_search.intent_index import index_intents
from subactor_search.intent_adapters import DocumentLines, adapt, evidence
from subactor_search.intent_query import compile_intent, intent_schema
from subactor_search.intent_search import (
    diagnose_pipeline_gap,
    find_toolchains,
    format_gap_toon,
    format_pipeline_plan,
    format_toolchain_mermaid,
    format_toolchain_toon,
    search_intents,
    simulate_pipeline_execution,
    validate_pipeline_plan,
)
from subactor_search.mcp_server import handle_message
from subactor_search.storage import connect


class IntentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'fleet'
        self.repo = self.root / 'any-owner' / 'opaque-name'
        self.repo.mkdir(parents=True)
        self.db = Path(self.temp.name) / 'index.sqlite'
        self.manifest = {'schema': 'wellmanifest.dsl/manifest/v1', 'id': 'opaque',
                         'purpose': 'Compile natural language into executable processes',
                         'domain': 'nlp-to-dsl', 'semantics': {'effectModel': 'controlled-effects'}}
        self.write('dsl-manifest.json', self.manifest)
        index_intents(self.db, self.root)

    def write(self, name, value):
        (self.repo / name).write_text(json.dumps(value) if not isinstance(value, str) else value)

    def test_paraphrase_and_evidence(self):
        hit = search_intents(self.db, 'Przetwarzanie opisu na DSL')['results'][0]
        self.assertEqual(hit['project'], 'any-owner/opaque-name')
        ev = hit['match']['evidence']
        self.assertEqual(ev['sha256'], hashlib.sha256((self.repo / ev['path']).read_bytes()).hexdigest())
        self.assertEqual(ev['selector'], '/purpose')
        self.assertFalse(hit['match']['verified_runtime'])
        self.assertEqual(hit['match']['inputs'], [])
        self.assertEqual(hit['match']['inferred_inputs'], ['natural-language'])

    def test_evidence_line_contract_for_unicode_and_mixed_newlines(self):
        body = "alpha\r\nbeta\nγ\u2028delta\rTAIL\n"
        doc = {'path': 'evidence.json', 'digest': 'source-hash', 'body': body}
        for needle, selector in [('TAIL', '/events/0'), ('\u2028', '/purpose'),
                                 ('not-present', '/missing'), ('', '')]:
            with self.subTest(needle=needle):
                position = body.find(needle) if needle else -1
                start = body[:position].count('\n') + 1 if position >= 0 else 1
                lines = body.splitlines()
                end = min(len(lines), start + 7)
                expected = {'path': doc['path'], 'sha256': doc['digest'], 'line_start': start,
                            'line_end': max(start, end), 'selector': selector,
                            'excerpt': '\n'.join(lines[start - 1:end])[:1600]}
                from subactor_search.indexer import redact
                expected['excerpt'] = redact(expected['excerpt'])
                self.assertEqual(evidence(doc, selector, needle), expected)

    def test_many_records_split_one_document_once_and_reuse_needles(self):
        source = {'path': 'intract-scan.json', 'digest': 'source-hash',
                  'body': json.dumps([
                      {'file': 'src/a.py', 'line': i + 1, 'scope': 'function',
                       'intent': 'search.capability_' + str(i % 8)}
                      for i in range(512)], indent=2)}
        with patch('subactor_search.intent_adapters.DocumentLines', wraps=DocumentLines) as build_index:
            records, quality, gaps = adapt(source)
        self.assertEqual(len(records), 512)
        self.assertEqual(quality, [])
        self.assertEqual(gaps, [])
        self.assertEqual(build_index.call_count, 1)
        self.assertEqual(len(source['_evidence_line_index'].positions), 8)

    def test_evidence_index_matches_splitlines_for_every_python_boundary(self):
        separators = ['\n', '\r', '\r\n', '\v', '\f', '\x1c', '\x1d', '\x1e',
                      '\x85', '\u2028', '\u2029']
        body = ''.join(f'line-{i}{separator}' for i, separator in enumerate(separators)) + 'tail'
        doc = {'path': 'all-lines.json', 'digest': 'all-separators', 'body': body}
        for needle in ['line-0', 'line-2', 'line-10', 'tail', 'absent']:
            position = body.find(needle)
            start = body[:position].count('\n') + 1 if position >= 0 else 1
            lines = body.splitlines()
            end = min(len(lines), start + 7)
            with self.subTest(needle=needle):
                hit = evidence(doc, '/selector', needle)
                self.assertEqual(hit['line_start'], start)
                self.assertEqual(hit['line_end'], max(start, end))
                self.assertEqual(hit['excerpt'], '\n'.join(lines[start - 1:end]))

    def test_incremental_skips_adapter_and_redacts_metadata(self):
        with patch('subactor_search.intent_index.adapt', side_effect=AssertionError('unchanged projection reparsed')):
            self.assertEqual(index_intents(self.db, self.root)['unchanged'], 1)
        self.manifest['documentation'] = {'commands': ['ghp_' + 'x' * 30]}
        self.write('dsl-manifest.json', self.manifest)
        index_intents(self.db, self.root)
        hit = search_intents(self.db, 'capability:nl-to-dsl')['results'][0]
        self.assertEqual(hit['match']['commands'], ['[REDACTED]'])

    def test_filters_and_same_record_conjunction(self):
        for suffix in ('project:missing/*', 'org:missing', 'effect:none', 'input:source-code',
                       'output:findings'):
            with self.subTest(suffix=suffix):
                self.assertEqual(search_intents(self.db, 'capability:nl-to-dsl ' + suffix)['results'], [])
        self.assertEqual(len(search_intents(self.db, 'capability:nl-to-dsl input:natural-language effect:controlled-effects')['results']), 1)
        self.write('README.md', 'Detect recurring failure patterns and propose improvements.')
        index_intents(self.db, self.root)
        self.assertEqual(search_intents(self.db, 'capability:nl-to-dsl,failure-analysis')['results'], [])

    def test_query_validation(self):
        for query in ('capability:', 'capability:x limit:0', 'capability:x surprise:y',
                      'capability:x capability:y', 'wykrywaj błędy bez sieci',
                      'napraw wszystko', 'DSL', 'capability:x project:../bad!'):
            with self.subTest(query=query), self.assertRaises(ValueError):
                compile_intent(query)
        query = compile_intent('Projekty do przetwarzania opisu na DSL')
        self.assertEqual(query.project, '*')
        self.assertEqual(compile_intent(query.dsl()).capabilities, query.capabilities)

    def test_translation_paraphrases_preserve_capability_and_direction(self):
        for text in ('Przetłumacz opis na DSL', 'Zamień język naturalny na DSL',
                     'Konwertuj opis użytkownika do DSL', 'Translate natural language into DSL'):
            with self.subTest(text=text):
                self.assertEqual(compile_intent(text).capabilities, ('nl-to-dsl',))
        for text in ('Przetłumacz DSL na opis', 'Convert DSL to natural language',
                     'Przetłumacz opis na DSL bez sieci'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                compile_intent(text)

    def test_read_only_uri_roundtrip_and_retrieval(self):
        query = compile_intent('capability:nl-to-dsl input:natural-language io:declared project:żółć/*')
        uri = query.uri()
        self.assertTrue(uri.startswith('search://intent/query?'))
        decoded = compile_intent(uri)
        self.assertEqual(decoded.dsl(), query.dsl())
        self.assertEqual(decoded.project, 'żółć/*')
        self.assertEqual(decoded.mode, 'uri')
        wide = compile_intent('capability:nl-to-dsl project:' + 'ż' * 200 + ' org:' + 'ć' * 200)
        self.assertEqual(compile_intent(wide.uri()).dsl(), wide.dsl())
        result = search_intents(self.db, 'search://intent/query?capability=nl-to-dsl&limit=1')
        self.assertEqual(result['results'][0]['project'], 'any-owner/opaque-name')
        self.assertEqual(result['uri'], 'search://intent/query?capability=nl-to-dsl&limit=1')

    def test_uri_rejects_unregistered_actions_and_invalid_parameters(self):
        for uri in ('https://intent/query?capability=nl-to-dsl',
                    'search://intent/delete?capability=nl-to-dsl',
                    'search://user@intent/query?capability=nl-to-dsl',
                    'search://intent:80/query?capability=nl-to-dsl',
                    'search://intent/query?capability=nl-to-dsl#fragment',
                    'search://intent/query?capability=nl-to-dsl&capability=code-to-schema',
                    'search://intent/query?capability=nl-to-dsl&execute=true',
                    'search://intent/query?capability=',
                    'search://intent/query?capability=nl-to-dsl&limit=0',
                    'search://intent/query?capability=nl-to-dsl&io=unknown',
                    'search://intent/query?capability=%ZZ',
                    'search://intent/query?capability=%FF',
                    'search://intent/query?capability=nl-to-dsl%0A',
                    'search://intent/query?capability=nl-to-dsl\n',
                    'search://intent/query?capability=nl-to-dsl&orphan'):
            with self.subTest(uri=uri), self.assertRaises(ValueError):
                compile_intent(uri)

    def test_declared_io_never_admits_vocabulary_inference(self):
        base = 'capability:nl-to-dsl input:natural-language'
        self.assertEqual(len(search_intents(self.db, base)['results']), 1)
        self.assertEqual(search_intents(self.db, base + ' io:declared')['results'], [])
        # Fixture a producer's explicit I/O. Existing Intract scan rows do not
        # export it; this test must not pretend that adapter verifies it.
        db = connect(self.db, write=True)
        try:
            row = db.execute('SELECT id,body FROM intent_records LIMIT 1').fetchone()
            body = json.loads(row['body'])
            body.update(inputs=['natural-language'], outputs=['dsl'])
            with db:
                db.execute('UPDATE intent_records SET body=? WHERE id=?', (json.dumps(body), row['id']))
        finally:
            db.close()
        result = search_intents(self.db, base + ' output:dsl io:declared')
        self.assertEqual(result['results'][0]['match']['inputs'], ['natural-language'])

    def test_incremental_and_scoped_deletion(self):
        self.assertEqual(index_intents(self.db, self.root)['unchanged'], 1)
        other = self.root / 'other' / 'keep'
        other.mkdir(parents=True)
        (other / 'README.md').write_text('Detect recurring failure patterns.')
        index_intents(self.db, self.root)
        self.manifest['purpose'] = 'Compare DSL manifests for compatibility'
        self.write('dsl-manifest.json', self.manifest)
        self.assertEqual(index_intents(self.db, self.root, ['any-owner'])['indexed'], 1)
        self.assertEqual(search_intents(self.db, 'capability:nl-to-dsl')['results'], [])
        self.assertEqual(len(search_intents(self.db, 'capability:failure-analysis')['results']), 1)
        (self.repo / 'dsl-manifest.json').unlink()
        self.repo.rmdir()
        self.assertEqual(index_intents(self.db, self.root, ['any-owner'])['removed'], 1)
        self.assertEqual(len(search_intents(self.db, 'capability:failure-analysis')['results']), 1)

    def test_error_retains_and_recovers_snapshot(self):
        with patch('subactor_search.intent_index.acquire_intents', return_value={'id':'any-owner/opaque-name','error':'unreadable'}):
            self.assertEqual(len(index_intents(self.db, self.root)['failed']), 1)
        self.assertIn('last_refresh_error', search_intents(self.db, 'capability:nl-to-dsl')['results'][0]['coverage'])
        index_intents(self.db, self.root)
        self.assertNotIn('last_refresh_error', search_intents(self.db, 'capability:nl-to-dsl')['results'][0]['coverage'])

    def test_malformed_symlink_and_false_mention(self):
        self.write('dsl-manifest.json', '{broken')
        self.write('README.md', 'A tool integrating NL, DSL and Python.\n\n```\nCompile natural language to DSL.\n```')
        self.write('intract-scan.json', {'unexpected':'shape'})
        outside = Path(self.temp.name) / 'external.json'
        outside.write_text(json.dumps(self.manifest))
        (self.repo / 'schema.json').symlink_to(outside)
        index_intents(self.db, self.root)
        self.assertEqual(search_intents(self.db, 'capability:nl-to-dsl')['results'], [])
        db = connect(self.db)
        try:
            coverage = json.loads(db.execute('SELECT coverage FROM intent_projects').fetchone()[0])
        finally:
            db.close()
        self.assertIn('dsl-manifest.json:invalid_json', coverage['gaps'])
        self.assertIn('schema.json:unsafe_path', coverage['gaps'])

    def test_analyzer_contracts_and_reflex_advisory(self):
        self.write('intract-scan.json', [{'file':'src/auth.py','line':3,'scope':'function','intent':'validate.permission'}])
        self.write('project_schema.json', {'system':{'type':'code2schema'},'modules':[{'path':'src/read.py','functions':[
            {'name':'read','role':'query','side_effects':['filesystem'],'docstring':'Read records'}]}]})
        self.write('reflex-report.json', {'schema':'reflex.analysis/v1','events':[
            {'repository':'any-owner/opaque-name','head_sha':'old','outcome':'failure','failure_code':'X'}]})
        index_intents(self.db, self.root)
        contract = search_intents(self.db, 'capability:validate.permission')['results'][0]
        self.assertEqual(contract['match']['inputs'], [])
        self.assertFalse(contract['match']['target']['source_verified'])
        self.assertFalse(contract['quality'][0]['head_matches'])
        self.assertEqual(contract['quality'][0]['authority'], 'advisory_only')
        analyzed = search_intents(self.db, 'capability:cqrs.query effect:filesystem')['results'][0]
        self.assertEqual(analyzed['match']['basis'], 'analyzer_report')

    def test_no_read_side_creation_or_root_collision(self):
        missing = Path(self.temp.name) / 'missing.sqlite'
        with self.assertRaises(ValueError):
            search_intents(missing, 'capability:nl-to-dsl')
        self.assertFalse(missing.exists())
        root2 = Path(self.temp.name) / 'other-root'
        (root2 / 'any-owner' / 'opaque-name').mkdir(parents=True)
        with self.assertRaises(ValueError):
            index_intents(self.db, root2)

    def test_cli_http_mcp_parity(self):
        self.assert_interface_parity('capability:nl-to-dsl')

    def test_uri_cli_http_mcp_parity(self):
        self.assert_interface_parity('search://intent/query?capability=nl-to-dsl&limit=1')

    def assert_interface_parity(self, query):
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(['--db', str(self.db), 'intent', query, '--json']), 0)
        cli = json.loads(output.getvalue())
        server = make_server(self.db, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urlopen(f'http://127.0.0.1:{server.server_port}/intent?' + urlencode({'q':query})) as response:
                http = json.load(response)
        finally:
            server.shutdown(); server.server_close(); thread.join()
        response = handle_message({'jsonrpc':'2.0','id':1,'method':'tools/call',
                                   'params':{'name':'search_intents','arguments':{'query':query}}}, self.db)
        mcp = response['result']['structuredContent']
        self.assertEqual(cli['results'], http['results'])
        self.assertEqual(cli['results'], mcp['results'])

    def test_acquire_intents_with_snapshot_and_fallback(self):
        from types import SimpleNamespace
        from subactor_search.intent_index import acquire_intents
        snap = SimpleNamespace(head='1234567890abcdef1234567890abcdef12345678', errors=[])
        res = acquire_intents(('any-owner/opaque-name', self.repo), snapshot=snap)
        self.assertEqual(res['head'], '1234567890abcdef1234567890abcdef12345678')
        snap_err = SimpleNamespace(head=None, errors=['untracked_walk_incomplete'])
        res_err = acquire_intents(('any-owner/opaque-name', self.repo), snapshot=snap_err)
        self.assertIn('head', res_err)

    def test_domain_filtering_dsl_and_uri(self):
        query = compile_intent('capability:nl-to-dsl domain:nlp*')
        self.assertEqual(query.domain, 'nlp*')
        self.assertEqual(compile_intent(query.dsl()).domain, 'nlp*')
        self.assertEqual(compile_intent(query.uri()).domain, 'nlp*')

        # Matches exact domain and glob
        self.assertEqual(len(search_intents(self.db, 'capability:nl-to-dsl domain:nlp-to-dsl')['results']), 1)
        self.assertEqual(len(search_intents(self.db, 'capability:nl-to-dsl domain:nlp*')['results']), 1)
        self.assertEqual(len(search_intents(self.db, 'domain:nlp*')['results']), 1)

        # Mismatched domain returns no results
        self.assertEqual(search_intents(self.db, 'capability:nl-to-dsl domain:other-domain')['results'], [])
        self.assertEqual(search_intents(self.db, 'domain:nonexistent*')['results'], [])

    def test_sumd_descriptor_indexing_and_evidence(self):
        sumd_content = """# Demo Library
- **domain**: nlp-tools
- **name**: demo-lib

Convert natural language into executable processes.

## Intent

Compile natural language to DSL workflows.
"""
        sumd_repo = self.root / 'any-owner' / 'sumd-project'
        sumd_repo.mkdir(parents=True, exist_ok=True)
        (sumd_repo / 'SUMD.md').write_text(sumd_content, encoding='utf-8')
        index_intents(self.db, self.root)

        res = search_intents(self.db, 'domain:nlp-tools')
        self.assertGreaterEqual(len(res['results']), 1)
        match = res['results'][0]['match']
        self.assertEqual(match['domain'], 'nlp-tools')
        self.assertEqual(match['source_schema'], 'sumd.declaration')
        self.assertEqual(match['evidence']['path'], 'SUMD.md')
        self.assertIn('natural language', match['evidence']['excerpt'].lower())

    def test_expanded_vocabulary_concepts_and_paraphrases(self):
        cases = [
            ('Generuj polecenia powłoki z opisu', ('nl-to-cmd',)),
            ('Transform natural language into shell commands', ('nl-to-cmd',)),
            ('Przetwarzanie opisu na URI akcji', ('nl-to-uri',)),
            ('Translate natural language into action uri', ('nl-to-uri',)),
            ('Analiza i orkiestracja potoków', ('pipeline-analysis',)),
            ('Analyze and compose processing pipelines', ('pipeline-analysis',)),
            ('Wizualizacja przepływu i diagram mermaid z kodu', ('code-to-flow',)),
            ('Extract flowchart and execution flow from code', ('code-to-flow',)),
            ('Wyszukiwanie projektów w indeksie semantycznym', ('semantic-retrieval',)),
            ('Semantic retrieval of codebase and projects', ('semantic-retrieval',)),
            ('Analiza i orkiestracja ticketów', ('ticket-orchestration',)),
            ('Autonomous ticket analysis and backlog orchestration', ('ticket-orchestration',)),
            ('Planfile DAG analysis and task scheduling', ('ticket-orchestration',)),
        ]
        for query_text, expected_caps in cases:
            with self.subTest(query=query_text):
                query = compile_intent(query_text)
                self.assertEqual(query.capabilities, expected_caps)

    def test_toon_serialization_and_interfaces(self):
        from subactor_search.intent_search import format_toon

        res = search_intents(self.db, 'capability:nl-to-dsl')
        toon = format_toon(res)
        self.assertTrue(toon.startswith('# toon: subactor.search/intent-result/v1'))
        self.assertIn('count: 1', toon)
        self.assertIn('Q: capability:nl-to-dsl', toon)
        self.assertIn('R[1]:', toon)
        self.assertIn('P: any-owner/opaque-name', toon)
        self.assertIn('C: nl-to-dsl', toon)
        self.assertIn('E: dsl-manifest.json#L', toon)

        # CLI --toon flag
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(['--db', str(self.db), 'intent', 'capability:nl-to-dsl', '--toon']), 0)
        self.assertIn('# toon: subactor.search/intent-result/v1', output.getvalue())

        # HTTP format=toon
        server = make_server(self.db, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f'http://127.0.0.1:{server.server_port}/intent?' + urlencode({'q': 'capability:nl-to-dsl', 'format': 'toon'})
            with urlopen(url) as response:
                self.assertEqual(response.status, 200)
                self.assertIn('text/plain', response.headers.get('Content-Type'))
                body = response.read().decode('utf-8')
                self.assertIn('# toon: subactor.search/intent-result/v1', body)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

        # MCP format="toon"
        mcp_res = handle_message({
            'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
            'params': {'name': 'search_intents', 'arguments': {'query': 'capability:nl-to-dsl', 'format': 'toon'}}
        }, self.db)
        self.assertIn('# toon: subactor.search/intent-result/v1', mcp_res['result']['content'][0]['text'])
        self.assertEqual(mcp_res['result']['structuredContent']['status'], 'ok')

    def test_stage_filtering_and_schema(self):
        schema = intent_schema()
        self.assertEqual(schema["stages"], ["execute", "extract", "generate", "validate"])

        # DSL compile stage
        q_gen = compile_intent("stage:generate")
        self.assertEqual(q_gen.stage, "generate")
        q_glob = compile_intent("stage:gen*")
        self.assertEqual(q_glob.stage, "gen*")
        with self.assertRaises(ValueError):
            compile_intent("stage:invalid_stage_name")

        # NL compile stage
        q_nl = compile_intent("etap: walidacja", mode="nl")
        self.assertEqual(q_nl.stage, "validate")
        q_nl2 = compile_intent("stage: extract", mode="nl")
        self.assertEqual(q_nl2.stage, "extract")

        # Search with stage filter
        hit_gen = search_intents(self.db, "stage:generate")
        self.assertEqual(hit_gen["status"], "ok")
        self.assertEqual(hit_gen["results"][0]["project"], "any-owner/opaque-name")
        self.assertEqual(hit_gen["results"][0]["match"]["stage"], "generate")

        hit_ext = search_intents(self.db, "stage:extract")
        self.assertEqual(hit_ext["status"], "no_evidence")

    def test_toolchain_composition_search(self):
        # Set up second repository with dsl-comparison
        repo2 = self.root / "wellmanifest" / "diff-dsl"
        repo2.mkdir(parents=True, exist_ok=True)
        manifest2 = {
            "schema": "wellmanifest.dsl/manifest/v1",
            "id": "diff-dsl",
            "purpose": "Compare DSLs and find composition opportunities",
            "domain": "dsl-analysis",
            "semantics": {"effectModel": "pure"},
        }
        (repo2 / "dsl-manifest.json").write_text(json.dumps(manifest2))
        index_intents(self.db, self.root)

        # Depth 1 match: natural-language -> dsl
        d1 = find_toolchains(self.db, "natural-language", "dsl", max_depth=1)
        self.assertEqual(d1["status"], "ok")
        self.assertEqual(d1["count"], 1)
        self.assertEqual(d1["toolchains"][0]["length"], 1)
        self.assertEqual(d1["toolchains"][0]["stages"], ["generate"])

        # Depth 2 match: natural-language -> dsl-manifest -> compatibility-report
        d2 = find_toolchains(self.db, "natural-language", "compatibility-report", max_depth=2)
        self.assertEqual(d2["status"], "ok")
        self.assertEqual(d2["count"], 1)
        tc = d2["toolchains"][0]
        self.assertEqual(tc["length"], 2)
        self.assertEqual(tc["stages"], ["generate", "validate"])
        self.assertEqual(tc["connections"], [{"from_step": 1, "to_step": 2, "type": "dsl-manifest"}])
        self.assertEqual(tc["steps"][0]["project"], "any-owner/opaque-name")
        self.assertEqual(tc["steps"][1]["project"], "wellmanifest/diff-dsl")

        # Invalid arguments
        with self.assertRaises(ValueError):
            find_toolchains(self.db, "", "compatibility-report")
        with self.assertRaises(ValueError):
            find_toolchains(self.db, "natural-language", "", max_depth=0)
        with self.assertRaises(ValueError):
            find_toolchains(self.db, "natural-language", "output", max_depth=4)

        # TOON format
        toon = format_toolchain_toon(d2)
        self.assertIn("# toon: subactor.search/toolchain-result/v1", toon)
        self.assertIn("I: natural-language -> O: compatibility-report", toon)
        self.assertIn("TC[1]:", toon)
        self.assertIn("1. [generate] any-owner/opaque-name:", toon)
        self.assertIn("2. [validate] wellmanifest/diff-dsl:", toon)

        # CLI toolchain command
        out_cli = StringIO()
        with redirect_stdout(out_cli):
            self.assertEqual(
                main(["--db", str(self.db), "toolchain", "-i", "natural-language", "-o", "compatibility-report", "--toon"]),
                0,
            )
        self.assertIn("# toon: subactor.search/toolchain-result/v1", out_cli.getvalue())

        # HTTP GET /toolchain
        server = make_server(self.db, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/toolchain?" + urlencode(
                {"input": "natural-language", "output": "compatibility-report", "format": "toon"}
            )
            with urlopen(url) as response:
                self.assertEqual(response.status, 200)
                body = response.read().decode("utf-8")
                self.assertIn("# toon: subactor.search/toolchain-result/v1", body)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

        # MCP find_toolchain
        mcp_res = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "find_toolchain",
                    "arguments": {
                        "input": "natural-language",
                        "output": "compatibility-report",
                        "format": "toon",
                    },
                },
            },
            self.db,
        )
        self.assertIn("# toon: subactor.search/toolchain-result/v1", mcp_res["result"]["content"][0]["text"])
        self.assertEqual(mcp_res["result"]["structuredContent"]["status"], "ok")
        self.assertEqual(mcp_res["result"]["structuredContent"]["count"], 1)

    def test_toolchain_constraints(self):
        repo2 = self.root / "wellmanifest" / "diff-dsl"
        repo2.mkdir(parents=True, exist_ok=True)
        manifest2 = {
            "schema": "wellmanifest.dsl/manifest/v1",
            "id": "diff-dsl",
            "purpose": "Compare DSLs and find composition opportunities",
            "domain": "dsl-analysis",
            "semantics": {"effectModel": "pure"},
        }
        (repo2 / "dsl-manifest.json").write_text(json.dumps(manifest2))
        index_intents(self.db, self.root)

        # via constraint
        res_via_proj = find_toolchains(self.db, "natural-language", "compatibility-report", via="wellmanifest/*")
        self.assertEqual(res_via_proj["count"], 1)
        res_via_domain = find_toolchains(self.db, "natural-language", "compatibility-report", via="dsl-analysis")
        self.assertEqual(res_via_domain["count"], 1)
        res_via_none = find_toolchains(self.db, "natural-language", "compatibility-report", via="*nonexistent*")
        self.assertEqual(res_via_none["count"], 0)

        # stage constraint
        res_stage_val = find_toolchains(self.db, "natural-language", "compatibility-report", stage="validate")
        self.assertEqual(res_stage_val["count"], 1)
        res_stage_gen = find_toolchains(self.db, "natural-language", "compatibility-report", stage="generate")
        self.assertEqual(res_stage_gen["count"], 1)
        res_stage_ext = find_toolchains(self.db, "natural-language", "compatibility-report", stage="extract")
        self.assertEqual(res_stage_ext["count"], 0)
        with self.assertRaises(ValueError):
            find_toolchains(self.db, "natural-language", "compatibility-report", stage="invalid-stage")

        # max_effect constraint: opaque-name is controlled-effects, diff-dsl is pure
        res_pure = find_toolchains(self.db, "natural-language", "compatibility-report", max_effect="pure")
        self.assertEqual(res_pure["count"], 0)
        res_read = find_toolchains(self.db, "natural-language", "compatibility-report", max_effect="read")
        self.assertEqual(res_read["count"], 0)
        res_ctrl = find_toolchains(self.db, "natural-language", "compatibility-report", max_effect="controlled-effects")
        self.assertEqual(res_ctrl["count"], 1)
        res_sys = find_toolchains(self.db, "natural-language", "compatibility-report", max_effect="system-effects")
        self.assertEqual(res_sys["count"], 1)
        with self.assertRaises(ValueError):
            find_toolchains(self.db, "natural-language", "compatibility-report", max_effect="super-powers")

    def test_toolchain_mermaid_and_plan_export(self):
        repo2 = self.root / "wellmanifest" / "diff-dsl"
        repo2.mkdir(parents=True, exist_ok=True)
        manifest2 = {
            "schema": "wellmanifest.dsl/manifest/v1",
            "id": "diff-dsl",
            "purpose": "Compare DSLs and find composition opportunities",
            "domain": "dsl-analysis",
            "semantics": {"effectModel": "pure"},
        }
        (repo2 / "dsl-manifest.json").write_text(json.dumps(manifest2))
        index_intents(self.db, self.root)

        d2 = find_toolchains(self.db, "natural-language", "compatibility-report", max_depth=2)
        self.assertEqual(d2["count"], 1)

        # Mermaid visualization
        mermaid = format_toolchain_mermaid(d2)
        self.assertTrue(mermaid.startswith("flowchart LR"))
        self.assertIn("subgraph tc1", mermaid)
        self.assertIn("tc1_s1", mermaid)
        self.assertIn("tc1_s2", mermaid)
        self.assertIn("any-owner/opaque-name", mermaid)
        self.assertIn("wellmanifest/diff-dsl", mermaid)
        self.assertIn("dsl-manifest", mermaid)

        # Empty Mermaid
        d_empty = find_toolchains(self.db, "natural-language", "nonexistent")
        mermaid_empty = format_toolchain_mermaid(d_empty)
        self.assertTrue(mermaid_empty.startswith("flowchart LR"))
        self.assertIn("empty", mermaid_empty)

        # Plan export
        plan = format_pipeline_plan(d2)
        self.assertEqual(plan["schema"], "subactor.pipeline/plan/v1")
        self.assertEqual(plan["status"], "ok")
        self.assertEqual(plan["input"], "natural-language")
        self.assertEqual(plan["output"], "compatibility-report")
        self.assertEqual(len(plan["steps"]), 2)
        self.assertEqual(plan["steps"][0]["step_id"], "step-1")
        self.assertEqual(plan["steps"][0]["depends_on"], [])
        self.assertEqual(plan["steps"][0]["project"], "any-owner/opaque-name")
        self.assertEqual(plan["steps"][0]["stage"], "generate")
        self.assertEqual(plan["steps"][1]["step_id"], "step-2")
        self.assertEqual(plan["steps"][1]["depends_on"], ["step-1"])
        self.assertEqual(plan["steps"][1]["project"], "wellmanifest/diff-dsl")
        self.assertEqual(plan["steps"][1]["stage"], "validate")

        # Empty Plan
        plan_empty = format_pipeline_plan(d_empty)
        self.assertEqual(plan_empty["status"], "no_plan")
        self.assertEqual(plan_empty["steps"], [])

    def test_toolchain_cli_http_mcp_extensions(self):
        repo2 = self.root / "wellmanifest" / "diff-dsl"
        repo2.mkdir(parents=True, exist_ok=True)
        manifest2 = {
            "schema": "wellmanifest.dsl/manifest/v1",
            "id": "diff-dsl",
            "purpose": "Compare DSLs and find composition opportunities",
            "domain": "dsl-analysis",
            "semantics": {"effectModel": "pure"},
        }
        (repo2 / "dsl-manifest.json").write_text(json.dumps(manifest2))
        index_intents(self.db, self.root)

        # CLI --mermaid
        out_mm = StringIO()
        with redirect_stdout(out_mm):
            self.assertEqual(
                main(["--db", str(self.db), "toolchain", "-i", "natural-language", "-o", "compatibility-report", "--mermaid"]),
                0,
            )
        self.assertIn("flowchart LR", out_mm.getvalue())

        # CLI --plan
        out_plan = StringIO()
        with redirect_stdout(out_plan):
            self.assertEqual(
                main(["--db", str(self.db), "toolchain", "-i", "natural-language", "-o", "compatibility-report", "--plan"]),
                0,
            )
        parsed_plan = json.loads(out_plan.getvalue())
        self.assertEqual(parsed_plan["schema"], "subactor.pipeline/plan/v1")
        self.assertEqual(len(parsed_plan["steps"]), 2)

        # CLI with filter --via
        out_via = StringIO()
        with redirect_stdout(out_via):
            self.assertEqual(
                main(["--db", str(self.db), "toolchain", "-i", "natural-language", "-o", "compatibility-report", "--via", "*diff-dsl*", "--json"]),
                0,
            )
        res_cli_via = json.loads(out_via.getvalue())
        self.assertEqual(res_cli_via["count"], 1)

        # HTTP format=mermaid and format=plan
        server = make_server(self.db, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            # mermaid
            url_mm = f"http://127.0.0.1:{server.server_port}/toolchain?" + urlencode(
                {"input": "natural-language", "output": "compatibility-report", "format": "mermaid"}
            )
            with urlopen(url_mm) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("text/vnd.mermaid", resp.headers.get("Content-Type"))
                body_mm = resp.read().decode("utf-8")
                self.assertIn("flowchart LR", body_mm)

            # plan
            url_plan = f"http://127.0.0.1:{server.server_port}/toolchain?" + urlencode(
                {"input": "natural-language", "output": "compatibility-report", "format": "plan"}
            )
            with urlopen(url_plan) as resp:
                self.assertEqual(resp.status, 200)
                body_plan = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(body_plan["schema"], "subactor.pipeline/plan/v1")

            # filters via HTTP
            url_filt = f"http://127.0.0.1:{server.server_port}/toolchain?" + urlencode(
                {"input": "natural-language", "output": "compatibility-report", "max_effect": "pure"}
            )
            with urlopen(url_filt) as resp:
                self.assertEqual(resp.status, 200)
                body_filt = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(body_filt["count"], 0)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

        # MCP find_toolchain with mermaid format and filters
        mcp_mm = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 20,
                "method": "tools/call",
                "params": {
                    "name": "find_toolchain",
                    "arguments": {
                        "input": "natural-language",
                        "output": "compatibility-report",
                        "format": "mermaid",
                        "via": "*diff*",
                    },
                },
            },
            self.db,
        )
        self.assertIn("flowchart LR", mcp_mm["result"]["content"][0]["text"])

        # MCP find_toolchain with plan format
        mcp_plan = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 21,
                "method": "tools/call",
                "params": {
                    "name": "find_toolchain",
                    "arguments": {
                        "input": "natural-language",
                        "output": "compatibility-report",
                        "format": "plan",
                    },
                },
            },
            self.db,
        )
        self.assertEqual(mcp_plan["result"]["structuredContent"]["schema"], "subactor.pipeline/plan/v1")
        self.assertEqual(len(mcp_plan["result"]["structuredContent"]["steps"]), 2)

    def test_validate_pipeline_plan(self):
        repo2 = self.root / "wellmanifest" / "diff-dsl"
        repo2.mkdir(parents=True, exist_ok=True)
        manifest2 = {
            "schema": "wellmanifest.dsl/manifest/v1",
            "id": "diff-dsl",
            "purpose": "Compare DSLs and find composition opportunities",
            "domain": "dsl-analysis",
            "semantics": {"effectModel": "pure"},
        }
        (repo2 / "dsl-manifest.json").write_text(json.dumps(manifest2))
        index_intents(self.db, self.root)

        # 1. Valid plan from find_toolchains
        tc_res = find_toolchains(self.db, "natural-language", "compatibility-report", max_depth=2)
        valid_plan = format_pipeline_plan(tc_res)
        res = validate_pipeline_plan(valid_plan)
        self.assertTrue(res["valid"])
        self.assertEqual(res["status"], "valid")
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["step_count"], 2)
        self.assertEqual(res["peak_effect"], "controlled-effects")

        # 2. Invalid inputs (not a dict, empty dict, empty steps)
        self.assertFalse(validate_pipeline_plan("not-a-dict")["valid"])
        self.assertFalse(validate_pipeline_plan({})["valid"])
        self.assertFalse(validate_pipeline_plan({"schema": "subactor.pipeline/plan/v1", "status": "ok", "steps": []})["valid"])

        # 3. Cycle detection
        cyclic_plan = {
            "schema": "subactor.pipeline/plan/v1",
            "status": "ok",
            "input": "a",
            "output": "b",
            "steps": [
                {"id": "step-1", "stage": "extract", "inputs": ["a"], "outputs": ["mid"], "depends_on": ["step-2"]},
                {"id": "step-2", "stage": "validate", "inputs": ["mid"], "outputs": ["b"], "depends_on": ["step-1"]},
            ],
        }
        res_cycle = validate_pipeline_plan(cyclic_plan)
        self.assertFalse(res_cycle["valid"])
        self.assertTrue(any("cykliczn" in err.lower() for err in res_cycle["errors"]))

        # 4. Self dependency
        self_dep_plan = {
            "schema": "subactor.pipeline/plan/v1",
            "status": "ok",
            "steps": [
                {"id": "step-1", "stage": "extract", "inputs": ["a"], "outputs": ["b"], "depends_on": ["step-1"]},
            ],
        }
        res_self = validate_pipeline_plan(self_dep_plan)
        self.assertFalse(res_self["valid"])
        self.assertTrue(any("pętla" in err.lower() or "samego siebie" in err.lower() for err in res_self["errors"]))

        # 5. Missing dependency
        missing_dep_plan = {
            "schema": "subactor.pipeline/plan/v1",
            "status": "ok",
            "steps": [
                {"id": "step-1", "stage": "extract", "inputs": ["a"], "outputs": ["b"], "depends_on": ["ghost-step"]},
            ],
        }
        res_missing = validate_pipeline_plan(missing_dep_plan)
        self.assertFalse(res_missing["valid"])
        self.assertTrue(any("niezdefiniowanego" in err.lower() for err in res_missing["errors"]))

        # 6. Warnings: stage regression and disconnected types
        regressive_plan = {
            "schema": "subactor.pipeline/plan/v1",
            "status": "ok",
            "input": "unmatched-in",
            "output": "unmatched-out",
            "steps": [
                {"id": "step-1", "stage": "execute", "inputs": ["in-1"], "outputs": ["out-1"], "depends_on": []},
                {"id": "step-2", "stage": "extract", "inputs": ["in-2"], "outputs": ["out-2"], "depends_on": ["step-1"]},
            ],
        }
        res_reg = validate_pipeline_plan(regressive_plan)
        self.assertTrue(res_reg["valid"])  # warnings do not invalidate the plan
        self.assertTrue(any("Regresja etapu" in w for w in res_reg["warnings"]))
        self.assertTrue(any("Niezgodność typów danych" in w for w in res_reg["warnings"]))

    def test_validate_pipeline_plan_interfaces(self):
        repo2 = self.root / "wellmanifest" / "diff-dsl"
        repo2.mkdir(parents=True, exist_ok=True)
        manifest2 = {
            "schema": "wellmanifest.dsl/manifest/v1",
            "id": "diff-dsl",
            "purpose": "Compare DSLs and find composition opportunities",
            "domain": "dsl-analysis",
            "semantics": {"effectModel": "pure"},
        }
        (repo2 / "dsl-manifest.json").write_text(json.dumps(manifest2))
        index_intents(self.db, self.root)

        # CLI: toolchain --validate
        out_cli = StringIO()
        with redirect_stdout(out_cli):
            code = main(["--db", str(self.db), "toolchain", "-i", "natural-language", "-o", "compatibility-report", "--validate"])
            self.assertEqual(code, 0)
        cli_res = json.loads(out_cli.getvalue())
        self.assertEqual(cli_res["schema"], "subactor.pipeline/plan-validation/v1")
        self.assertTrue(cli_res["valid"])

        # CLI: validate-plan <file>
        plan_file = self.repo / "test_plan.json"
        tc_res = find_toolchains(self.db, "natural-language", "compatibility-report", max_depth=2)
        plan_file.write_text(json.dumps(format_pipeline_plan(tc_res)))

        out_val = StringIO()
        with redirect_stdout(out_val):
            code = main(["--db", str(self.db), "validate-plan", str(plan_file)])
            self.assertEqual(code, 0)
        val_file_res = json.loads(out_val.getvalue())
        self.assertTrue(val_file_res["valid"])

        # HTTP: GET /pipeline/validate
        server = make_server(self.db, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url_get = f"http://127.0.0.1:{server.server_port}/pipeline/validate?" + urlencode(
                {"input": "natural-language", "output": "compatibility-report"}
            )
            with urlopen(url_get) as resp:
                self.assertEqual(resp.status, 200)
                body = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(body["schema"], "subactor.pipeline/plan-validation/v1")
                self.assertTrue(body["valid"])

            # HTTP: POST /pipeline/validate
            from urllib.request import Request
            req = Request(
                f"http://127.0.0.1:{server.server_port}/pipeline/validate",
                data=plan_file.read_bytes(),
                headers={"Content-Type": "application/json", "Host": "127.0.0.1"},
                method="POST",
            )
            with urlopen(req) as resp:
                self.assertEqual(resp.status, 200)
                body_post = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(body_post["valid"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

        # MCP: validate_pipeline_plan
        mcp_res = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 30,
                "method": "tools/call",
                "params": {
                    "name": "validate_pipeline_plan",
                    "arguments": {
                        "plan": format_pipeline_plan(tc_res),
                    },
                },
            },
            self.db,
        )
        self.assertEqual(mcp_res["result"]["structuredContent"]["schema"], "subactor.pipeline/plan-validation/v1")
        self.assertTrue(mcp_res["result"]["structuredContent"]["valid"])

    def test_chain_query_dsl_and_nl_compilation(self):
        # DSL chain: and toolchain:
        q1 = compile_intent("chain:source-code->documentation")
        self.assertEqual(q1.chain, "source-code->documentation")
        self.assertEqual(q1.chain_endpoints, ("source-code", "documentation"))
        self.assertIn("chain:", q1.dsl())
        self.assertIn("source-code->documentation", q1.dsl())

        q2 = compile_intent("toolchain:natural-language->dsl")
        self.assertEqual(q2.chain, "natural-language->dsl")
        self.assertEqual(q2.chain_endpoints, ("natural-language", "dsl"))

        # NL Polish and English phrases
        q3 = compile_intent("znajdź łańcuch od natural-language do documentation")
        self.assertEqual(q3.chain, "natural-language->documentation")

        q4 = compile_intent("pokaz potok z source-code do flowchart")
        self.assertEqual(q4.chain, "source-code->flowchart")

        q5 = compile_intent("find pipeline from natural-language to dsl")
        self.assertEqual(q5.chain, "natural-language->dsl")

        q6 = compile_intent("pipeline source-code -> documentation")
        self.assertEqual(q6.chain, "source-code->documentation")

        q7 = compile_intent("pipeline: source-code -> documentation", mode="nl")
        self.assertEqual(q7.chain, "source-code->documentation")

        # Invalid syntax tests
        with self.assertRaises(ValueError):
            compile_intent("chain:invalid")
        with self.assertRaises(ValueError):
            compile_intent("chain:in->")
        with self.assertRaises(ValueError):
            compile_intent("chain:->out")

    def test_search_intents_with_embedded_chain(self):
        repo2 = self.root / "wellmanifest" / "diff-dsl"
        repo2.mkdir(parents=True, exist_ok=True)
        manifest2 = {
            "schema": "wellmanifest.dsl/manifest/v1",
            "id": "diff-dsl",
            "purpose": "Compare DSLs and find composition opportunities",
            "domain": "dsl-analysis",
            "semantics": {"effectModel": "pure"},
        }
        (repo2 / "dsl-manifest.json").write_text(json.dumps(manifest2))
        index_intents(self.db, self.root)

        res = search_intents(self.db, "chain:natural-language->compatibility-report")
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["retrieval"]["basis"], "toolchain_composition")
        self.assertIn("toolchain", res)
        self.assertGreaterEqual(res["toolchain"]["count"], 1)
        self.assertIn("plan", res)
        self.assertEqual(res["plan"]["schema"], "subactor.pipeline/plan/v1")
        self.assertIn("mermaid", res)
        self.assertTrue(res["mermaid"].startswith("flowchart LR"))

        # Verify format_toon includes TC: line
        toon_out = format_toolchain_toon(res["toolchain"])
        self.assertIn("TC[", toon_out)
        res_toon = format_toolchain_toon(res["toolchain"])
        self.assertTrue(len(res_toon) > 0)

    def test_simulate_pipeline_execution_dag(self):
        repo2 = self.root / "wellmanifest" / "diff-dsl"
        repo2.mkdir(parents=True, exist_ok=True)
        manifest2 = {
            "schema": "wellmanifest.dsl/manifest/v1",
            "id": "diff-dsl",
            "purpose": "Compare DSLs and find composition opportunities",
            "domain": "dsl-analysis",
            "semantics": {"effectModel": "pure"},
        }
        (repo2 / "dsl-manifest.json").write_text(json.dumps(manifest2))
        index_intents(self.db, self.root)

        # 1. Sequential pipeline from search
        tc_res = find_toolchains(self.db, "natural-language", "compatibility-report", max_depth=2)
        plan_seq = format_pipeline_plan(tc_res)
        sim_seq = simulate_pipeline_execution(plan_seq)

        self.assertEqual(sim_seq["schema"], "subactor.pipeline/simulation/v1")
        self.assertTrue(sim_seq["success"])
        self.assertEqual(sim_seq["status"], "completed")
        self.assertEqual(sim_seq["step_count"], 2)
        self.assertEqual(sim_seq["batch_count"], 2)
        self.assertEqual(sim_seq["concurrency_factor"], 1.0)
        self.assertEqual(sim_seq["batches"][0]["level"], 0)
        self.assertEqual(sim_seq["batches"][1]["level"], 1)
        self.assertEqual(sim_seq["unresolved_inputs"], [])
        self.assertIn("compatibility-report", sim_seq["artifacts"])

        # 2. Parallel DAG plan (2 concurrent root steps + 1 joining leaf step)
        plan_par = {
            "schema": "subactor.pipeline/plan/v1",
            "status": "ok",
            "input": "source-code",
            "output": "documentation",
            "steps": [
                {
                    "id": "step-1",
                    "stage": "extract",
                    "project": "org/ast-extractor",
                    "inputs": ["source-code"],
                    "outputs": ["ast"],
                    "effects": ["read"],
                    "depends_on": [],
                },
                {
                    "id": "step-2",
                    "stage": "extract",
                    "project": "org/comment-extractor",
                    "inputs": ["source-code"],
                    "outputs": ["comments"],
                    "effects": ["read"],
                    "depends_on": [],
                },
                {
                    "id": "step-3",
                    "stage": "generate",
                    "project": "org/doc-generator",
                    "inputs": ["ast", "comments"],
                    "outputs": ["documentation"],
                    "effects": ["pure"],
                    "depends_on": ["step-1", "step-2"],
                },
            ],
        }
        sim_par = simulate_pipeline_execution(plan_par)
        self.assertTrue(sim_par["success"])
        self.assertEqual(sim_par["step_count"], 3)
        self.assertEqual(sim_par["batch_count"], 2)
        self.assertEqual(sim_par["concurrency_factor"], 1.5)
        # Batch 1 should contain 2 parallel steps
        self.assertEqual(sim_par["batches"][0]["step_count"], 2)
        self.assertEqual({s["id"] for s in sim_par["batches"][0]["steps"]}, {"step-1", "step-2"})
        # Batch 2 should contain the joining step
        self.assertEqual(sim_par["batches"][1]["step_count"], 1)
        self.assertEqual(sim_par["batches"][1]["steps"][0]["id"], "step-3")
        self.assertEqual(sim_par["unresolved_inputs"], [])

        # 3. Unresolved input detection
        plan_unres = {
            "schema": "subactor.pipeline/plan/v1",
            "status": "ok",
            "input": "source-code",
            "output": "documentation",
            "steps": [
                {
                    "id": "step-1",
                    "stage": "generate",
                    "inputs": ["missing-artifact"],
                    "outputs": ["documentation"],
                    "depends_on": [],
                },
            ],
        }
        sim_unres = simulate_pipeline_execution(plan_unres)
        self.assertTrue(sim_unres["success"])
        self.assertEqual(len(sim_unres["unresolved_inputs"]), 1)
        self.assertEqual(sim_unres["unresolved_inputs"][0]["input"], "missing-artifact")

        # 4. Invalid plan handling
        sim_err = simulate_pipeline_execution({"schema": "wrong", "status": "error"})
        self.assertFalse(sim_err["success"])
        self.assertEqual(sim_err["status"], "validation_failed")
        self.assertGreater(len(sim_err["errors"]), 0)

    def test_simulate_pipeline_execution_interfaces(self):
        repo2 = self.root / "wellmanifest" / "diff-dsl"
        repo2.mkdir(parents=True, exist_ok=True)
        manifest2 = {
            "schema": "wellmanifest.dsl/manifest/v1",
            "id": "diff-dsl",
            "purpose": "Compare DSLs and find composition opportunities",
            "domain": "dsl-analysis",
            "semantics": {"effectModel": "pure"},
        }
        (repo2 / "dsl-manifest.json").write_text(json.dumps(manifest2))
        index_intents(self.db, self.root)

        # CLI: toolchain --simulate
        out_cli = StringIO()
        with redirect_stdout(out_cli):
            code = main(["--db", str(self.db), "toolchain", "-i", "natural-language", "-o", "compatibility-report", "--simulate"])
            self.assertEqual(code, 0)
        cli_res = json.loads(out_cli.getvalue())
        self.assertEqual(cli_res["schema"], "subactor.pipeline/simulation/v1")
        self.assertTrue(cli_res["success"])
        self.assertEqual(cli_res["concurrency_factor"], 1.0)

        # CLI: simulate-plan <file>
        plan_file = self.repo / "test_sim_plan.json"
        tc_res = find_toolchains(self.db, "natural-language", "compatibility-report", max_depth=2)
        plan_file.write_text(json.dumps(format_pipeline_plan(tc_res)))

        out_sim = StringIO()
        with redirect_stdout(out_sim):
            code = main(["--db", str(self.db), "simulate-plan", str(plan_file)])
            self.assertEqual(code, 0)
        sim_file_res = json.loads(out_sim.getvalue())
        self.assertEqual(sim_file_res["schema"], "subactor.pipeline/simulation/v1")
        self.assertTrue(sim_file_res["success"])

        # HTTP: GET /pipeline/simulate
        server = make_server(self.db, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url_get = f"http://127.0.0.1:{server.server_port}/pipeline/simulate?" + urlencode(
                {"input": "natural-language", "output": "compatibility-report"}
            )
            with urlopen(url_get) as resp:
                self.assertEqual(resp.status, 200)
                body = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(body["schema"], "subactor.pipeline/simulation/v1")
                self.assertTrue(body["success"])

            # HTTP: POST /pipeline/simulate
            from urllib.request import Request
            req = Request(
                f"http://127.0.0.1:{server.server_port}/pipeline/simulate",
                data=plan_file.read_bytes(),
                headers={"Content-Type": "application/json", "Host": "127.0.0.1"},
                method="POST",
            )
            with urlopen(req) as resp:
                self.assertEqual(resp.status, 200)
                body_post = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(body_post["success"])
                self.assertEqual(body_post["step_count"], 2)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

        # MCP: simulate_pipeline_execution
        mcp_res = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 40,
                "method": "tools/call",
                "params": {
                    "name": "simulate_pipeline_execution",
                    "arguments": {
                        "plan": format_pipeline_plan(tc_res),
                    },
                },
            },
            self.db,
        )
        self.assertEqual(mcp_res["result"]["structuredContent"]["schema"], "subactor.pipeline/simulation/v1")
        self.assertTrue(mcp_res["result"]["structuredContent"]["success"])

    def test_find_toolchains_bidirectional_wildcard(self):
        repo2 = self.root / "wellmanifest" / "diff-dsl"
        repo2.mkdir(parents=True, exist_ok=True)
        manifest2 = {
            "schema": "wellmanifest.dsl/manifest/v1",
            "id": "diff-dsl",
            "purpose": "Compare DSLs and find composition opportunities",
            "domain": "dsl-analysis",
            "semantics": {"effectModel": "pure"},
        }
        (repo2 / "dsl-manifest.json").write_text(json.dumps(manifest2))
        index_intents(self.db, self.root)

        # Wildcard query input: "natural*" and output "*report"
        tc1 = find_toolchains(self.db, "natural*", "*report")
        self.assertGreaterEqual(tc1["count"], 1)
        self.assertEqual(tc1["toolchains"][0]["input"], "natural-language")
        self.assertEqual(tc1["toolchains"][0]["output"], "compatibility-report")

        # Wildcard query input: "*language" and output "compatibility*"
        tc2 = find_toolchains(self.db, "*language", "compatibility*")
        self.assertGreaterEqual(tc2["count"], 1)

    def test_simulate_pipeline_execution_critical_path(self):
        # 1. Parallel DAG plan
        plan_par = {
            "schema": "subactor.pipeline/plan/v1",
            "status": "ok",
            "input": "source-code",
            "output": "documentation",
            "steps": [
                {
                    "id": "step-1",
                    "stage": "extract",
                    "project": "org/ast-extractor",
                    "inputs": ["source-code"],
                    "outputs": ["ast"],
                    "effects": ["read"],
                    "depends_on": [],
                },
                {
                    "id": "step-2",
                    "stage": "extract",
                    "project": "org/comment-extractor",
                    "inputs": ["source-code"],
                    "outputs": ["comments"],
                    "effects": ["read"],
                    "depends_on": [],
                },
                {
                    "id": "step-3",
                    "stage": "generate",
                    "project": "org/doc-generator",
                    "inputs": ["ast", "comments"],
                    "outputs": ["documentation"],
                    "effects": ["pure"],
                    "depends_on": ["step-1", "step-2"],
                },
            ],
        }
        sim_par = simulate_pipeline_execution(plan_par)
        self.assertTrue(sim_par["success"])
        self.assertEqual(sim_par["max_concurrency"], 2)
        self.assertEqual(sim_par["critical_path_length"], 2)
        self.assertEqual(len(sim_par["critical_path"]), 2)
        self.assertIn(sim_par["critical_path"][0], ["step-1", "step-2"])
        self.assertEqual(sim_par["critical_path"][1], "step-3")

    def test_diagnose_pipeline_gap(self):
        repo2 = self.root / "wellmanifest" / "diff-dsl"
        repo2.mkdir(parents=True, exist_ok=True)
        manifest2 = {
            "schema": "wellmanifest.dsl/manifest/v1",
            "id": "diff-dsl",
            "purpose": "Compare DSLs and find composition opportunities",
            "domain": "dsl-analysis",
            "semantics": {"effectModel": "pure"},
        }
        (repo2 / "dsl-manifest.json").write_text(json.dumps(manifest2))
        index_intents(self.db, self.root)

        # 1. Connected case
        gap_conn = diagnose_pipeline_gap(self.db, "natural-language", "compatibility-report")
        self.assertEqual(gap_conn["schema"], "subactor.pipeline/gap-diagnosis/v1")
        self.assertEqual(gap_conn["status"], "connected")
        self.assertFalse(gap_conn["gap_detected"])
        self.assertGreaterEqual(gap_conn["available_toolchains_count"], 1)

        # 2. Gap detected case
        gap_disc = diagnose_pipeline_gap(self.db, "natural-language", "unreachable-target-type")
        self.assertEqual(gap_disc["schema"], "subactor.pipeline/gap-diagnosis/v1")
        self.assertEqual(gap_disc["status"], "gap_detected")
        self.assertTrue(gap_disc["gap_detected"])
        self.assertEqual(gap_disc["available_toolchains_count"], 0)
        self.assertIn("dsl", gap_disc["source_produced_types"])

        # Format TOON
        toon = format_gap_toon(gap_disc)
        self.assertIn("GAP_DIAGNOSIS:", toon)
        self.assertIn("GAP_STATUS: gap_detected", toon)
        self.assertIn("SOURCE_TYPES: [dsl", toon)

    def test_search_intents_chain_gap_attachment(self):
        res = search_intents(self.db, "chain:natural-language->unreachable-target-type")
        self.assertEqual(res["status"], "no_evidence")
        self.assertIn("toolchain", res)
        self.assertEqual(res["toolchain"]["count"], 0)
        self.assertIn("gap_diagnosis", res)
        self.assertTrue(res["gap_diagnosis"]["gap_detected"])
        self.assertEqual(res["gap_diagnosis"]["status"], "gap_detected")

    def test_diagnose_pipeline_gap_interfaces(self):
        repo2 = self.root / "wellmanifest" / "diff-dsl"
        repo2.mkdir(parents=True, exist_ok=True)
        manifest2 = {
            "schema": "wellmanifest.dsl/manifest/v1",
            "id": "diff-dsl",
            "purpose": "Compare DSLs and find composition opportunities",
            "domain": "dsl-analysis",
            "semantics": {"effectModel": "pure"},
        }
        (repo2 / "dsl-manifest.json").write_text(json.dumps(manifest2))
        index_intents(self.db, self.root)

        # CLI: toolchain --diagnose
        out_diag = StringIO()
        with redirect_stdout(out_diag):
            code = main(["--db", str(self.db), "toolchain", "-i", "natural-language", "-o", "unreachable-type", "--diagnose"])
            self.assertEqual(code, 0)
        diag_res = json.loads(out_diag.getvalue())
        self.assertEqual(diag_res["schema"], "subactor.pipeline/gap-diagnosis/v1")
        self.assertTrue(diag_res["gap_detected"])

        # CLI: diagnose-gap (human-readable)
        out_cmd = StringIO()
        with redirect_stdout(out_cmd):
            code = main(["--db", str(self.db), "diagnose-gap", "-i", "natural-language", "-o", "unreachable-type"])
            self.assertEqual(code, 0)
        self.assertIn("Diagnostyka luki:", out_cmd.getvalue())

        # CLI: diagnose-gap --json
        out_json = StringIO()
        with redirect_stdout(out_json):
            code = main(["--db", str(self.db), "diagnose-gap", "-i", "natural-language", "-o", "unreachable-type", "--json"])
            self.assertEqual(code, 0)
        cmd_res = json.loads(out_json.getvalue())
        self.assertEqual(cmd_res["schema"], "subactor.pipeline/gap-diagnosis/v1")

        # CLI: diagnose-gap --toon
        out_toon = StringIO()
        with redirect_stdout(out_toon):
            code = main(["--db", str(self.db), "diagnose-gap", "-i", "natural-language", "-o", "unreachable-type", "--toon"])
            self.assertEqual(code, 0)
        self.assertIn("GAP_DIAGNOSIS:", out_toon.getvalue())

        # HTTP: GET /pipeline/diagnose
        server = make_server(self.db, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url_get = f"http://127.0.0.1:{server.server_port}/pipeline/diagnose?" + urlencode(
                {"input": "natural-language", "output": "unreachable-type"}
            )
            with urlopen(url_get) as resp:
                self.assertEqual(resp.status, 200)
                body = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(body["schema"], "subactor.pipeline/gap-diagnosis/v1")
                self.assertTrue(body["gap_detected"])

            url_toon = f"http://127.0.0.1:{server.server_port}/pipeline/diagnose?" + urlencode(
                {"input": "natural-language", "output": "unreachable-type", "format": "toon"}
            )
            with urlopen(url_toon) as resp:
                self.assertEqual(resp.status, 200)
                body_t = resp.read().decode("utf-8")
                self.assertIn("GAP_DIAGNOSIS:", body_t)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

        # MCP: diagnose_pipeline_gap
        mcp_res = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 50,
                "method": "tools/call",
                "params": {
                    "name": "diagnose_pipeline_gap",
                    "arguments": {
                        "input": "natural-language",
                        "output": "unreachable-type",
                    },
                },
            },
            self.db,
        )
        self.assertEqual(mcp_res["result"]["structuredContent"]["schema"], "subactor.pipeline/gap-diagnosis/v1")
        self.assertTrue(mcp_res["result"]["structuredContent"]["gap_detected"])





