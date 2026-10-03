"""Read-only NLPBridge JSON catalog projection; not a runtime validator.

Producer shape: autogrammar/nlpbridge@a5d0426bce9766fc329c65873e256100f1f7e4e3,
python/nlbridge/{catalog,contracts,common}.py. No provider or target is imported.
JSON Schema type names describe transport shapes, not inferred semantic kinds.
"""
import hashlib
import json
import re
from collections import Counter

from .intent_sources import strict_json

MAX_OPERATIONS = 512
TYPES = {'object', 'array', 'string', 'number', 'integer', 'boolean', 'null'}
ATOM = r'[a-z0-9]+(?:[.-][a-z0-9]+)*'
VERSION = r'(?:v(?:0|[1-9][0-9]*)|(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*))'
PROC_URI = re.compile(r'proc://' + ATOM + '/' + ATOM + '/' + ATOM + '/' + VERSION + r'\Z')


def schema_projection(schema):
    if not isinstance(schema, dict):
        raise ValueError('schema must be an object')
    types = schema.get('type', [])
    types = [types] if isinstance(types, str) else types
    if not isinstance(types, list) or any(not isinstance(kind, str) or kind not in TYPES for kind in types):
        raise ValueError('invalid schema type')
    fields = schema.get('properties', {})
    if (not isinstance(fields, dict) or len(fields) > 128
            or any(not name or len(name) > 200 for name in fields)):
        raise ValueError('invalid schema properties')
    encoded = json.dumps(schema, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    return sorted(set(types)), sorted(fields), hashlib.sha256(encoded).hexdigest()


def project_catalog(doc, make_record, make_evidence):
    path = doc['path']
    try:
        data = strict_json(doc['body'])
    except (ValueError, RecursionError):
        return [], [], [path + ':invalid_json']
    operations = data.get('operations') if isinstance(data, dict) else data
    if not isinstance(operations, list):
        return [], [], [path + ':invalid_nlpbridge_catalog']
    # Ambiguous identity is not resolved by picking whichever description wins.
    counts = Counter(op['uri'] for op in operations[:MAX_OPERATIONS]
                     if isinstance(op, dict) and isinstance(op.get('uri'), str))
    if any(count > 1 for count in counts.values()):
        return [], [], [path + ':duplicate_operation_uri']
    records, gaps = [], []
    prefix = '/operations' if isinstance(data, dict) else ''
    for number, op in enumerate(operations[:MAX_OPERATIONS]):
        try:
            if not isinstance(op, dict):
                raise ValueError('invalid operation')
            uri, desc, effects = op.get('uri'), op.get('desc'), op.get('effects', [])
            if (not isinstance(uri, str) or len(uri) > 512 or not PROC_URI.fullmatch(uri)
                    or not isinstance(desc, str) or not desc.strip() or len(desc) > 16000
                    or op.get('status', 'candidate') != 'declared'
                    or not isinstance(effects, list) or len(effects) > 64
                    or any(not isinstance(effect, str) or not effect or len(effect) >= 128 for effect in effects)):
                raise ValueError('invalid declared operation')
            inp, out = op.get('input_schema'), op.get('output_schema', {})
            if not isinstance(inp, dict) or inp.get('type') != 'object':
                raise ValueError('invalid input schema')
            inputs, input_fields, input_hash = schema_projection(inp)
            outputs, output_fields, output_hash = schema_projection(out)
            reported = op.get('digest')
            if reported is not None and (not isinstance(reported, str) or not re.fullmatch('[a-f0-9]{64}', reported)):
                raise ValueError('invalid reported digest')
            selector = f'{prefix}/{number}'
            item = make_record(doc, desc, 'nlpbridge.operation', selector=selector,
                               inputs=inputs, outputs=outputs, effects=sorted(set(effects)), priority=5, allow_unmapped=True)
            if item is None:
                gaps.append(path + ':unmapped_operation_description')
                continue
            if not item['capabilities']:
                gaps.append(path + ':unmapped_operation_capability')
            item.update(operation_uri=uri, input_fields=input_fields, output_fields=output_fields,
                        input_schema_sha256=input_hash, output_schema_sha256=output_hash,
                        reported_contract_digest=reported, capability_basis='description_inference',
                        io_basis='json_schema_types', contract_validation='structural_projection_only')
            item['evidence'] = make_evidence(doc, selector, uri)
            records.append(item)
        except (ValueError, TypeError, RecursionError):
            gaps.append(path + ':invalid_declared_operation')
    if len(operations) > MAX_OPERATIONS:
        gaps.append(path + ':record_limit')
    return records, [], gaps
