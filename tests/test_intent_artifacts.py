"""Opt-in artifacts and declared operation data never execute scanned code."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from subactor_search.intent_index import index_intents
from subactor_search.intent_search import search_intents
from subactor_search.storage import connect


class DeclaredArtifactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'fleet'
        self.repo = self.root / 'owner' / 'sample'
        self.repo.mkdir(parents=True)
        self.db = Path(self.temp.name) / 'intent.sqlite'

    def write(self, path, value):
        destination = self.repo / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(value if isinstance(value, str) else json.dumps(value, indent=2), encoding='utf-8')

    def configure(self, sources):
        self.write('search-intents.json', {'schema': 'subactor-search.intent-sources/v1', 'sources': sources})

    def coverage(self):
        with connect(self.db) as db:
            return json.loads(db.execute('SELECT coverage FROM intent_projects').fetchone()['coverage'])

    def hits(self, suffix=''):
        return search_intents(self.db, 'capability:nl-to-dsl ' + suffix)['results']

    def test_nested_report_is_opt_in_and_citation_keeps_real_path(self):
        path = 'docs/analysis/intract-scan.json'
        self.write(path, [{'file': 'src/never_import.py', 'line': 9, 'scope': 'function', 'intent': 'nl-to-dsl'}])
        self.write('src/never_import.py', "raise RuntimeError('must never import scanned code')")
        index_intents(self.db, self.root)
        self.assertEqual(self.hits(), [])
        self.configure([{'path': path}])
        index_intents(self.db, self.root)
        match = self.hits()[0]['match']
        self.assertEqual(match['evidence']['path'], path)
        self.assertEqual(match['evidence']['selector'], '/0')
        self.assertEqual(match['evidence']['sha256'], hashlib.sha256((self.repo / path).read_bytes()).hexdigest())
        self.assertFalse(match['target']['source_verified'])
        self.assertFalse(match['verified_runtime'])

    def test_config_change_and_removal_drop_old_records(self):
        self.write('reports/intract-first.json', [{'file': 'a.py', 'scope': 'function', 'intent': 'nl-to-dsl'}])
        self.write('reports/intract-other.json', [{'file': 'b.py', 'scope': 'function', 'intent': 'failure-analysis'}])
        self.configure([{'path': 'reports/intract-first.json'}])
        index_intents(self.db, self.root)
        self.assertEqual(len(self.hits()), 1)
        with patch('subactor_search.intent_index.adapt', side_effect=AssertionError('unchanged sources reparsed')):
            self.assertEqual(index_intents(self.db, self.root)['unchanged'], 1)
        self.configure([{'path': 'reports/intract-other.json'}])
        self.assertEqual(index_intents(self.db, self.root)['indexed'], 1)
        self.assertEqual(self.hits(), [])
        self.assertEqual(len(search_intents(self.db, 'capability:failure-analysis')['results']), 1)
        (self.repo / 'search-intents.json').unlink()
        index_intents(self.db, self.root)
        self.assertEqual(search_intents(self.db, 'capability:failure-analysis')['results'], [])

    def test_config_rejects_invalid_entries_as_a_whole(self):
        good = {'path': 'reports/intract-scan.json'}
        self.write(good['path'], [{'file': 'a.py', 'scope': 'function', 'intent': 'nl-to-dsl'}])
        bad_entries = [{'path': '../outside.json'}, {'path': '/etc/passwd'}, {'path': 'C:\\outside.json'},
                       {'path': 'reports/*.json'}, {'path': 'reports/x.py'}, {'path': ''},
                       {'path': good['path'], 'format': 'execute'}, {'path': good['path'], 'execute': True},
                       good]
        for bad in bad_entries:
            with self.subTest(bad=bad):
                self.configure([good, bad])
                index_intents(self.db, self.root)
                self.assertEqual(self.hits(), [])
                self.assertTrue(any('invalid_configuration' in gap for gap in self.coverage()['gaps']))

    def test_configuration_limits_duplicates_and_unknown_schema(self):
        configurations = [{'schema': 'unknown', 'sources': []},
                          {'schema': 'subactor-search.intent-sources/v1', 'sources': [{'path': f'{i}.json'} for i in range(17)]},
                          '{"schema":"subactor-search.intent-sources/v1","sources":[],"sources":[{}]}',
                          ' ' * (16 * 1024 + 1), '{broken']
        for configuration in configurations:
            with self.subTest(configuration=str(configuration)[:80]):
                self.write('search-intents.json', configuration)
                index_intents(self.db, self.root)
                self.assertTrue(self.coverage()['gaps'])

    def test_symlink_and_missing_sources_are_visible_gaps(self):
        outside = Path(self.temp.name) / 'outside'
        outside.mkdir()
        (outside / 'intract-scan.json').write_text('[{"file":"a.py","scope":"function","intent":"nl-to-dsl"}]')
        (self.repo / 'linked').symlink_to(outside, target_is_directory=True)
        self.configure([{'path': 'linked/intract-scan.json'}, {'path': 'missing.json'}])
        index_intents(self.db, self.root)
        self.assertEqual(self.hits(), [])
        self.assertIn('linked/intract-scan.json:unsafe_path', self.coverage()['gaps'])
        self.assertIn('missing.json:missing_source', self.coverage()['gaps'])

    def test_oversize_artifact_is_not_read_without_a_bound(self):
        self.configure([{'path': 'large.json'}])
        self.write('large.json', ' ' * (4 * 1024 * 1024 + 1))
        index_intents(self.db, self.root)
        self.assertIn('large.json:byte_limit', self.coverage()['gaps'])

    def test_invalid_utf8_and_symlink_configuration_fail_visibly(self):
        self.configure([{'path': 'bad.json'}])
        (self.repo / 'bad.json').write_bytes(b'\xff')
        index_intents(self.db, self.root)
        self.assertIn('bad.json:invalid_utf8', self.coverage()['gaps'])
        (self.repo / 'search-intents.json').write_bytes(b'\xff')
        index_intents(self.db, self.root)
        self.assertIn('search-intents.json:invalid_configuration', self.coverage()['gaps'])
        config = self.repo / 'search-intents.json'
        config.unlink()
        external = Path(self.temp.name) / 'config.json'
        external.write_text('{"schema":"subactor-search.intent-sources/v1","sources":[]}')
        config.symlink_to(external)
        index_intents(self.db, self.root)
        self.assertIn('search-intents.json:unsafe_path', self.coverage()['gaps'])

    def test_aggregate_limit_is_preserved_for_configured_sources(self):
        paths = ['first.json', 'second.json', 'third.json']
        for path in paths:
            self.write(path, ' ' * (3 * 1024 * 1024))
        self.configure([{'path': path} for path in paths])
        index_intents(self.db, self.root)
        self.assertIn('third.json:byte_limit', self.coverage()['gaps'])
        self.assertEqual(self.coverage()['bytes'], 6 * 1024 * 1024)

    def operation(self, **changes):
        operation = {'uri': 'proc://nlp/compiler/translate/v1', 'desc': 'Compile natural language into DSL',
                     'status': 'declared', 'effects': ['read'],
                     'input_schema': {'type': 'object', 'properties': {'text': {'type': 'string'}}},
                     'output_schema': {'type': 'string'}}
        operation.update(changes)
        return operation

    def catalog(self, operations):
        path = 'contracts/catalog.json'
        self.write(path, {'operations': operations})
        self.configure([{'path': path, 'format': 'nlpbridge-catalog'}])
        index_intents(self.db, self.root)

    def test_catalog_exposes_declared_types_effects_and_schema_hashes(self):
        operation = self.operation(digest='a' * 64)
        self.catalog([operation])
        hit = self.hits('io:declared input:object output:string effect:read')[0]
        match = hit['match']
        self.assertEqual(match['operation_uri'], operation['uri'])
        self.assertEqual(match['input_fields'], ['text'])
        self.assertEqual(match['reported_contract_digest'], 'a' * 64)
        expected = hashlib.sha256(json.dumps(operation['input_schema'], ensure_ascii=False, sort_keys=True,
                                             separators=(',', ':')).encode()).hexdigest()
        self.assertEqual(match['input_schema_sha256'], expected)
        self.assertEqual(match['capability_basis'], 'description_inference')
        self.assertEqual(match['contract_validation'], 'structural_projection_only')
        self.assertFalse(match['verified_runtime'])
        self.assertEqual(match['evidence']['selector'], '/operations/0')
        self.assertEqual(self.hits('io:declared input:natural-language'), [])
        self.assertEqual(len(self.hits('input:natural-language')), 1)

    def test_catalog_rejects_candidate_invalid_or_duplicate_operation_identity(self):
        for operations in [[self.operation(status='candidate')], [self.operation(uri='https://user:secret@example.test/run')],
                           [self.operation(input_schema={})], [self.operation(effects='read')],
                           [self.operation(), self.operation()], [self.operation(digest='bogus')]]:
            with self.subTest(operations=operations):
                self.catalog(operations)
                self.assertEqual(self.hits(), [])
                self.assertTrue(self.coverage()['gaps'])

    def test_catalog_accepts_array_and_never_promotes_inferred_io(self):
        self.write('contracts/catalog.json', [self.operation(output_schema={})])
        self.configure([{'path': 'contracts/catalog.json', 'format': 'nlpbridge-catalog'}])
        index_intents(self.db, self.root)
        self.assertEqual(len(self.hits()), 1)
        self.assertEqual(self.hits()[0]['match']['outputs'], [])
        self.assertEqual(self.hits('io:declared output:dsl'), [])
        self.assertEqual(len(self.hits('output:dsl')), 1)

    def test_wellmanifest_usermanual_adaptation(self):
        manual_yaml = (
            "schema: wellmanifest.usermanual/v1\n"
            "id: sample:service\n"
            "name: Sample Service\n"
            "summary: Automated system metrics collector and exporter daemon.\n"
            "queries:\n"
            "  - id: sample.metrics.get\n"
            "    method: GET\n"
            "    endpoint: /api/metrics\n"
            "    description: Retrieve system metrics and node health.\n"
            "commands:\n"
            "  - id: sample.metrics.reset\n"
            "    method: POST\n"
            "    endpoint: /api/reset\n"
            "    description: Reset metrics collection counters.\n"
        )
        self.write("docs/usermanual.yaml", manual_yaml)
        index_intents(self.db, self.root)
        results = search_intents(self.db, "text:metrics")["results"]
        self.assertTrue(len(results) >= 1)
        match = results[0]["match"]
        self.assertIn("metrics", match["description"].lower())
        self.assertEqual(match["source_schema"], "wellmanifest.usermanual/v1")
        self.assertIn(match["evidence"]["path"], ("docs/usermanual.yaml", "usermanual.yaml"))

    def test_governance_manifest_adaptation(self):
        manifest_json = {
            "schema": "new-project.manifest/v1",
            "project": {
                "name": "sample",
                "description": "Distributed log aggregator and event streamer.",
                "domain": "telemetry"
            }
        }
        self.write(".governance/manifest.json", manifest_json)
        index_intents(self.db, self.root)
        results = search_intents(self.db, "text:aggregator")["results"]
        self.assertTrue(len(results) >= 1)
        match = results[0]["match"]
        self.assertIn("aggregator", match["description"].lower())
        self.assertEqual(match["source_schema"], "new-project.manifest/v1")

    def test_governance_v2_manifest_adaptation(self):
        manifest_v2 = {
            "$schema": "./manifest.schema.json",
            "schema": "new-project.governance/v2",
            "standard": {"id": "wellmanifest/new-project", "version": "0.20.81"},
            "project": {
                "name": "sample-v2",
                "description": "Reconciliation engine for distributed processes."
            }
        }
        self.write(".governance/manifest.json", manifest_v2)
        index_intents(self.db, self.root)
        results = search_intents(self.db, "text:reconciliation")["results"]
        self.assertTrue(len(results) >= 1)
        match = results[0]["match"]
        self.assertEqual(match["source_schema"], "new-project.governance/v2")


