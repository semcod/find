"""Unlabeled contracts stay discoverable without claiming semantic equivalence."""
import json
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

from subactor_search.__main__ import main, make_server
from subactor_search.intent_index import index_intents
from subactor_search.intent_query import compile_intent
from subactor_search.intent_search import search_intents
from subactor_search.mcp_server import handle_message
from subactor_search.storage import connect


class LexicalIntentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'fleet'
        self.repo = self.root / 'owner' / 'catalog'
        self.repo.mkdir(parents=True)
        self.db = Path(self.temp.name) / 'index.sqlite'
        self.operations = [
            self.operation('uppercase', 'Convert supplied text to uppercase.', ['read']),
            self.operation('word-count', 'Count whitespace-separated tokens, not linguistic word segmentation.', ['read']),
            self.operation('svg-to-png', 'Rasterize an SVG source into a PNG target file.', ['read', 'write']),
            self.operation('png-to-svg', 'Vectorize a PNG source into an SVG target file.', ['read', 'write']),
        ]
        self.write('catalog.json', {'operations': self.operations})
        self.write('search-intents.json', {'schema': 'subactor-search.intent-sources/v1',
                                         'sources': [{'path': 'catalog.json', 'format': 'nlpbridge-catalog'}]})
        index_intents(self.db, self.root)

    def write(self, name, value):
        (self.repo / name).write_text(json.dumps(value), encoding='utf-8')

    def operation(self, name, desc, effects):
        return {'uri': f'proc://demo/text/{name}/v1', 'desc': desc, 'status': 'declared', 'effects': effects,
                'input_schema': {'type': 'object', 'properties': {'text': {'type': 'string'}}},
                'output_schema': {'type': 'object'}}

    def test_unmapped_operations_are_retained_without_invented_capabilities(self):
        with connect(self.db) as db:
            rows = [json.loads(row['body']) for row in db.execute('SELECT body FROM intent_records')]
        self.assertEqual(len(rows), 4)
        self.assertEqual({row['operation_uri'] for row in rows}, {op['uri'] for op in self.operations})
        self.assertTrue(all(row['capabilities'] == [] and row['inputs'] == ['object'] for row in rows))
        self.assertTrue(all(row['capability_basis'] == 'description_inference' for row in rows))
        self.assertEqual(search_intents(self.db, 'capability:nl-to-dsl')['results'], [])

    def test_description_and_operation_identity_are_searchable(self):
        for text, name in [('uppercase', 'uppercase'), ('whitespace-separated', 'word-count'),
                           ('svg-to-png', 'svg-to-png'), ('png-to-svg', 'png-to-svg'),
                           ('proc://demo/text/svg-to-png/v1', 'svg-to-png')]:
            with self.subTest(text=text):
                result = search_intents(self.db, compile_intent('text:' + text).uri())
                self.assertEqual(len(result['results']), 1)
                self.assertEqual(result['results'][0]['match']['operation_uri'], f'proc://demo/text/{name}/v1')
                self.assertEqual(result['retrieval']['basis'], 'lexical_tokens')
                self.assertFalse(result['retrieval']['semantic_equivalence_verified'])
                self.assertFalse(result['results'][0]['match']['verified_runtime'])

    def test_multiple_operations_and_all_terms_with_same_record_filters(self):
        self.assertEqual(len(search_intents(self.db, 'text:proc')['results']), 4)
        self.assertEqual(len(search_intents(self.db, "text:'SVG PNG' effect:write io:declared input:object")['results']), 2)
        for query in ['text:uppercase effect:write', "text:'uppercase rasterize'", 'text:uppercase input:string',
                      'text:uppercase project:missing/*', 'text:uppercase org:missing',
                      'text:uppercase capability:nl-to-dsl']:
            with self.subTest(query=query):
                self.assertEqual(search_intents(self.db, query)['results'], [])
        self.assertEqual(len(search_intents(self.db, 'text:proc limit:2')['results']), 2)

    def test_capability_and_text_must_match_the_same_operation(self):
        self.operations.append(self.operation('compile', 'Compile natural language into DSL', ['read']))
        self.write('catalog.json', {'operations': self.operations})
        index_intents(self.db, self.root)
        self.assertEqual(len(search_intents(self.db, 'text:compile capability:nl-to-dsl')['results']), 1)
        self.assertEqual(search_intents(self.db, 'text:uppercase capability:nl-to-dsl')['results'], [])
        self.assertEqual(search_intents(self.db, 'text:compile capability:nl-to-dsl effect:write')['results'], [])

    def test_text_field_roundtrip_and_invalid_queries(self):
        query = compile_intent("text:'Zażółć word-count' io:declared limit:3")
        self.assertEqual(compile_intent(query.uri()).dsl(), query.dsl())
        for text in ['text:', "text:'   '", 'text:---', 'text:x text:y', "text:'a\nb'",
                     'text:' + 'a' * 301, "text:'" + ' '.join(str(i) for i in range(17)) + "'",
                     'search://intent/query?text=%00', 'project:owner/*']:
            with self.subTest(text=text), self.assertRaises(ValueError):
                compile_intent(text)
        with self.assertRaises(ValueError):
            compile_intent('napraw wszystko')

    def test_only_description_and_uri_are_lexical_evidence(self):
        with connect(self.db, write=True) as db:
            row = db.execute('SELECT id,body FROM intent_records LIMIT 1').fetchone()
            record = json.loads(row['body']); record['commands'] = ['hidden_command']
            record['evidence']['excerpt'] = 'hidden_secret'; record['input_fields'] = ['hidden_field']
            db.execute('UPDATE intent_records SET body=? WHERE id=?', (json.dumps(record), row['id']))
        for term in ['hidden_command', 'hidden_secret', 'hidden_field']:
            self.assertEqual(search_intents(self.db, 'text:' + term)['results'], [])

    def test_cli_http_and_mcp_use_the_same_validated_query(self):
        query = compile_intent('text:uppercase io:declared input:object').uri()
        expected = search_intents(self.db, query)['results'][0]['match']['operation_uri']
        stream = StringIO()
        with redirect_stdout(stream):
            self.assertEqual(main(['--db', str(self.db), 'intent', query, '--json']), 0)
        self.assertEqual(json.loads(stream.getvalue())['results'][0]['match']['operation_uri'], expected)
        server = make_server(self.db, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            with urlopen(f'http://127.0.0.1:{server.server_port}/intent?' + urlencode({'q': query})) as response:
                self.assertEqual(json.load(response)['results'][0]['match']['operation_uri'], expected)
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)
        result = handle_message({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                                 'params': {'name': 'search_intents', 'arguments': {'query': query}}}, self.db)
        self.assertEqual(json.loads(result['result']['content'][0]['text'])['results'][0]['match']['operation_uri'], expected)
