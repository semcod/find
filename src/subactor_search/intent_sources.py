"""Opt-in read-only sources, never recursive discovery or executable bindings.

A repository may provide search-intents.json:
{"schema":"subactor-search.intent-sources/v1","sources":[
  {"path":"docs/analysis/intract-scan.json"},
  {"path":"contracts/catalog.json","format":"nlpbridge-catalog"}]}
Paths are explicit repository-relative JSON files. Default root sources remain.
"""
import json
from pathlib import PurePosixPath

from .indexer import digest, safe_file

CONFIG_PATH = 'search-intents.json'
CONFIG_SCHEMA = 'subactor-search.intent-sources/v1'
MAX_CONFIG_BYTES = 16 * 1024
MAX_SOURCES = 16
FORMATS = {'auto', 'nlpbridge-catalog'}


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def _constant(value):
    raise ValueError('nonfinite JSON constant')


def strict_json(body):
    return json.loads(body, object_pairs_hook=_object, parse_constant=_constant)


def declared_sources(repo):
    """Return admitted declarations, config provenance and visible gaps."""
    config = repo / CONFIG_PATH
    if not config.exists() and not config.is_symlink():
        return [], None, []
    provenance = {'path': CONFIG_PATH}
    if not safe_file(repo, CONFIG_PATH):
        return [], provenance, [CONFIG_PATH + ':unsafe_path']
    with config.open('rb') as stream:
        raw = stream.read(MAX_CONFIG_BYTES + 1)
    if len(raw) > MAX_CONFIG_BYTES:
        provenance['prefix_sha256'] = digest(raw)
        return [], provenance, [CONFIG_PATH + ':byte_limit']
    provenance['sha256'] = digest(raw)
    try:
        data = strict_json(raw.decode('utf-8'))
        if (not isinstance(data, dict) or set(data) != {'schema', 'sources'}
                or data['schema'] != CONFIG_SCHEMA or not isinstance(data['sources'], list)
                or len(data['sources']) > MAX_SOURCES):
            raise ValueError('invalid configuration')
        sources, seen = [], set()
        for source in data['sources']:
            if (not isinstance(source, dict) or 'path' not in source
                    or not set(source) <= {'path', 'format'}):
                raise ValueError('invalid source')
            path, fmt = source['path'], source.get('format', 'auto')
            if (not isinstance(path, str) or not path or len(path) > 240
                    or any(ord(char) < 32 or ord(char) == 127 for char in path)
                    or any(char in path for char in '\\:*?[]')
                    or PurePosixPath(path).is_absolute()
                    or str(PurePosixPath(path)) != path or '..' in PurePosixPath(path).parts
                    or not path.endswith('.json') or path == CONFIG_PATH
                    or path in seen or not isinstance(fmt, str) or fmt not in FORMATS):
                raise ValueError('invalid source path or format')
            seen.add(path)
            sources.append({'path': path, 'format': fmt})
        return sources, provenance, []
    except (ValueError, UnicodeError, RecursionError):
        return [], provenance, [CONFIG_PATH + ':invalid_configuration']
