"""Read projections owned by existing tools; never load or execute target code.

Contracts: wellmanifest.dsl/manifest/v1 (also consumed by diff-dsl), Intract
`scan --json` rows, code2schema SchemaIR and reflex.analysis/v1. No analyzer
implementation is vendored. Descriptions are declarations, not runtime proof.
"""

import json
import re

from .indexer import redact
from .intent_query import VOCABULARY, concepts

VERSION = "intent-adapters/v1"
MAX_RECORDS = 512


def strings(value):
    return sorted({x[:200] for x in value if isinstance(x, str)}) if isinstance(value, list) else []


def evidence(doc, selector="", needle=""):
    text = doc["body"]
    position = text.find(needle) if needle else -1
    start = text[:position].count("\n") + 1 if position >= 0 else 1
    lines = text.splitlines()
    end = min(len(lines), start + 7)
    return {"path": doc["path"], "sha256": doc["digest"], "line_start": start,
            "line_end": max(start, end), "selector": selector,
            "excerpt": redact("\n".join(lines[start - 1:end]))[:1600]}


def record(doc, description, *, source_schema, selector="", capabilities=None,
           inputs=(), outputs=(), effects=(), domain="", commands=(), priority=1, target=None):
    inferred = concepts(description) if capabilities is None else list(capabilities)
    if not inferred:
        return None
    return {"capabilities": sorted(set(inferred)), "description": redact(description)[:1200],
            "inputs": list(inputs), "outputs": list(outputs), "effects": list(effects),
            "domain": domain, "commands": list(commands), "source_schema": source_schema,
            "basis": "declared" if source_schema != "code2schema.SchemaIR" else "analyzer_report",
            "verified_runtime": False, "priority": priority, "target": target,
            "evidence": evidence(doc, selector, description)}


def projected_description(doc, description, source_schema, **kwargs):
    """Concept-derived I/O kinds are marked separately from explicit contracts."""
    item = record(doc, description, source_schema=source_schema,
                  capabilities=concepts(description + " " + kwargs.get("domain", "")), **kwargs)
    if item:
        item["inferred_inputs"] = sorted({v for c in item["capabilities"] for v in VOCABULARY.get(c, {}).get("inputs", [])})
        item["inferred_outputs"] = sorted({v for c in item["capabilities"] for v in VOCABULARY.get(c, {}).get("outputs", [])})
    return item


def adapt(doc):
    """Return records, quality observations and explicit projection gaps."""
    path, body = doc["path"], doc["body"]
    records, quality, gaps = [], [], []
    if path.lower() == "readme.md":
        # Bound inference to introductory prose, with local context per block.
        # Avoid allowing a mention in a usage example to become a capability.
        intro = "\n".join(body.splitlines()[:120])
        intro = re.sub(r"```.*?```|~~~.*?~~~", "", intro, flags=re.S)
        for paragraph in re.split(r"\n\s*\n", intro):
            prose = paragraph.strip()
            if not prose or prose.startswith(("#", "|", "!", "<", "[", "-", "*", ">")):
                continue
            item = projected_description(doc, prose, "readme.declaration")
            if item:
                records.append(item)
        return records[:24], quality, gaps
    if not path.endswith(".json"):
        return records, quality, gaps
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return [], [], [path + ":invalid_json"]
    if path == "dsl-manifest.json":
        if not isinstance(data, dict) or data.get("schema") != "wellmanifest.dsl/manifest/v1":
            return [], [], [path + ":unsupported_manifest_schema"]
        if not all(isinstance(data.get(k), str) for k in ("id", "purpose", "domain")):
            return [], [], [path + ":invalid_manifest_fields"]
        semantics, documentation = data.get("semantics", {}), data.get("documentation", {})
        if not isinstance(semantics, dict) or not isinstance(documentation, dict):
            return [], [], [path + ":invalid_manifest_fields"]
        effect = semantics.get("effectModel")
        item = projected_description(doc, data["purpose"], data["schema"], selector="/purpose",
                                     domain=data["domain"], effects=[effect] if isinstance(effect, str) else [],
                                     commands=strings(documentation.get("commands")), priority=4)
        if item:
            mappings = data.get("mappings", [])
            item["mappings"] = [{k: v[k] for k in ("standard", "version", "relation", "uri")
                                 if isinstance(v.get(k), str)} for v in mappings[:30] if isinstance(v, dict)] if isinstance(mappings, list) else []
            records.append(item)
    elif path.startswith("intract-"):
        # The canonical CLI scan rows intentionally have no I/O/effect fields.
        if not isinstance(data, list):
            return [], [], [path + ":expected_intract_scan_rows"]
        for i, row in enumerate(data[:MAX_RECORDS]):
            if not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in ("file", "intent", "scope")):
                gaps.append(path + ":invalid_intract_row")
                continue
            key = row["intent"]
            if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,99}", key):
                gaps.append(path + ":invalid_intract_intent")
                continue
            records.append(record(doc, key, source_schema="intract.scan", selector=f"/{i}",
                                  capabilities=[key], domain=str(row.get("domain", ""))[:200], priority=5,
                                  target={"reported_file": row["file"][:300], "reported_line": row.get("line"),
                                          "source_verified": False}))
        if len(data) > MAX_RECORDS:
            gaps.append(path + ":record_limit")
    elif isinstance(data, dict) and data.get("schema") == "reflex.analysis/v1":
        events = data.get("events", [])
        if not isinstance(events, list):
            return [], [], [path + ":invalid_reflex_events"]
        for i, event in enumerate(events[:MAX_RECORDS]):
            if isinstance(event, dict) and isinstance(event.get("repository"), str):
                quality.append({"repository": event["repository"], "head_sha": event.get("head_sha"),
                                "outcome": event.get("outcome"), "failure_code": event.get("failure_code"),
                                "authority": "advisory_only", "evidence": evidence(doc, f"/events/{i}")})
        if len(events) > MAX_RECORDS:
            gaps.append(path + ":record_limit")
    elif isinstance(data, dict) and isinstance(data.get("system"), dict) and data["system"].get("type") == "code2schema":
        modules = data.get("modules", [])
        if not isinstance(modules, list):
            return [], [], [path + ":invalid_schema_modules"]
        for mi, module in enumerate(modules[:MAX_RECORDS]):
            if not isinstance(module, dict) or not isinstance(module.get("functions"), list):
                gaps.append(path + ":invalid_schema_module")
                continue
            for fi, function in enumerate(module["functions"][:MAX_RECORDS]):
                if len(records) >= MAX_RECORDS:
                    gaps.append(path + ":record_limit")
                    break
                if not isinstance(function, dict) or not isinstance(function.get("name"), str):
                    gaps.append(path + ":invalid_schema_function")
                    continue
                role = function.get("role", "unknown")
                description = function.get("docstring") or function["name"]
                if not isinstance(description, str) or role not in {"query", "command", "orchestrator", "unknown"}:
                    continue
                keys = concepts(description) + ["cqrs." + role]
                records.append(record(doc, description, source_schema="code2schema.SchemaIR",
                                      selector=f"/modules/{mi}/functions/{fi}", capabilities=keys,
                                      effects=strings(function.get("side_effects")), priority=3,
                                      target={"reported_file": str(module.get("path", ""))[:300],
                                              "symbol": function["name"][:200], "source_verified": False}))
        if len(modules) > MAX_RECORDS:
            gaps.append(path + ":record_limit")
    return records, quality, sorted(set(gaps))
