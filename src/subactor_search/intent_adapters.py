"""Read projections owned by existing tools; never load or execute target code.

Contracts: wellmanifest.dsl/manifest/v1 (also consumed by diff-dsl), Intract
`scan --json` rows, code2schema SchemaIR and reflex.analysis/v1. No analyzer
implementation is vendored. Descriptions are declarations, not runtime proof.
"""

import json
import re
try:
    import yaml
except ImportError:
    yaml = None
from array import array
from bisect import bisect_left

from .intent_contracts import project_catalog
from .indexer import redact
from .intent_query import VOCABULARY, concepts

VERSION = "intent-adapters/v9"
MAX_RECORDS = 512


def strings(value):
    return sorted({x[:200] for x in value if isinstance(x, str)}) if isinstance(value, list) else []


class DocumentLines:
    """Split a source once while retaining the adapter's LF line convention."""

    __slots__ = ("text", "line_starts", "line_ends", "lf_offsets", "positions")

    def __init__(self, text):
        self.text = text
        # Fixed-width offsets avoid a Python int object for every line in a
        # large, still byte-bounded report.
        line_starts, line_ends, lf_offsets = array("Q", [0]), array("Q"), array("Q")
        start, position = 0, 0
        breaks = "\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029"
        while position < len(text):
            char = text[position]
            if char not in breaks:
                position += 1
                continue
            line_ends.append(position)
            if char == "\n":
                lf_offsets.append(position)
                next_start = position + 1
            elif char == "\r" and position + 1 < len(text) and text[position + 1] == "\n":
                lf_offsets.append(position + 1)
                next_start = position + 2
            else:
                next_start = position + 1
            if next_start < len(text):
                line_starts.append(next_start)
            position = start = next_start
        if start < len(text):
            line_ends.append(len(text))
        self.line_starts = line_starts
        self.line_ends = line_ends
        self.lf_offsets = lf_offsets
        self.positions = {}

    def evidence(self, needle):
        position = -1
        if needle:
            if needle in self.positions:
                position = self.positions[needle]
            else:
                position = self.text.find(needle)
                if len(self.positions) < 64 and len(needle) <= 256:
                    self.positions[needle] = position
        start = bisect_left(self.lf_offsets, position) + 1 if position >= 0 else 1
        end = min(len(self.line_ends), start + 7)
        excerpt = "\n".join(self.text[self.line_starts[i]:self.line_ends[i]]
                             for i in range(start - 1, end))
        return start, max(start, end), excerpt


def document_lines(doc):
    index = doc.get("_evidence_line_index")
    if index is None or index.text is not doc["body"]:
        index = DocumentLines(doc["body"])
        doc["_evidence_line_index"] = index
    return index


def evidence(doc, selector="", needle=""):
    start, end, excerpt = document_lines(doc).evidence(needle)
    return {"path": doc["path"], "sha256": doc["digest"], "line_start": start,
            "line_end": max(start, end), "selector": selector,
            "excerpt": redact(excerpt)[:1600]}


def record(doc, description, *, source_schema, selector="", capabilities=None,
           inputs=(), outputs=(), effects=(), domain="", stage="", commands=(), priority=1, target=None, allow_unmapped=False):
    inferred = concepts(description) if capabilities is None else list(capabilities)
    if not inferred and not allow_unmapped:
        return None
    if not stage:
        for c in inferred:
            if c in VOCABULARY and "stage" in VOCABULARY[c]:
                stage = VOCABULARY[c]["stage"]
                break
    if not stage:
        desc_lower = description.lower()
        if any(w in desc_lower for w in ("validat", "walid", "sprawdz", "test", "check", "verify", "weryfik")):
            stage = "validate"
        elif any(w in desc_lower for w in ("gener", "tworz", "build", "buduj", "compil", "kompil", "emit")):
            stage = "generate"
        elif any(w in desc_lower for w in ("execut", "wykon", "run", "uruchom", "apply", "zastosuj")):
            stage = "execute"
        elif any(w in desc_lower for w in ("extract", "ekstrak", "analy", "analiz", "search", "szuk", "find", "znajd")):
            stage = "extract"
        elif source_schema == "intract.scan":
            stage = "validate"
        elif source_schema == "code2schema.SchemaIR":
            stage = "extract"
        else:
            stage = "extract"
    needle = description
    if isinstance(target, dict) and needle not in doc.get("body", ""):
        needle = target.get("symbol") or target.get("reported_file") or description
    return {"capabilities": sorted(set(inferred)), "description": redact(description)[:1200],
            "inputs": list(inputs), "outputs": list(outputs), "effects": list(effects),
            "domain": domain, "stage": stage, "commands": list(commands), "source_schema": source_schema,
            "basis": "declared" if source_schema not in ("code2schema.SchemaIR", "code2llm.projection/v1") else "analyzer_report",
            "verified_runtime": False, "priority": priority, "target": target,
            "evidence": evidence(doc, selector, needle)}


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
    basename = path.rsplit("/", 1)[-1]
    if path.lower() == "readme.md":
        # Bound inference to introductory prose, with local context per block.
        # Avoid allowing a mention in a usage example to become a capability.
        index = document_lines(doc)
        intro = "\n".join(index.text[index.line_starts[i]:index.line_ends[i]]
                            for i in range(min(120, len(index.line_ends))))
        intro = re.sub(r"```.*?```|~~~.*?~~~", "", intro, flags=re.S)
        for paragraph in re.split(r"\n\s*\n", intro):
            prose = paragraph.strip()
            if not prose or prose.startswith(("#", "|", "!", "<", "[", "-", "*", ">")):
                continue
            item = projected_description(doc, prose, "readme.declaration", priority=4)
            if item:
                records.append(item)
        return records[:24], quality, gaps
    if basename.lower() == "sumd.md":
        domain_match = re.search(r"^\s*[-*]?\s*\**domain\**\s*:\s*`?([^\n`]+)`?", body, flags=re.M | re.I)
        domain = domain_match.group(1).strip() if domain_match else ""
        index = document_lines(doc)
        intro = "\n".join(index.text[index.line_starts[i]:index.line_ends[i]]
                          for i in range(min(120, len(index.line_ends))))
        intro = re.sub(r"```.*?```|~~~.*?~~~", "", intro, flags=re.S)
        for paragraph in re.split(r"\n\s*\n", intro):
            prose = paragraph.strip()
            if not prose or prose.startswith(("#", "|", "!", "<", "[", "-", "*", ">")):
                continue
            item = projected_description(doc, prose, "sumd.declaration", domain=domain, priority=4)
            if item:
                records.append(item)
        intent_match = re.search(r"^##\s+Intent\s*\n+([^#\n][^\n]+)", body, flags=re.M)
        if intent_match:
            intent_prose = intent_match.group(1).strip()
            if intent_prose:
                item = projected_description(doc, intent_prose, "sumd.declaration",
                                             selector="/intent", domain=domain, priority=4, allow_unmapped=True)
                if item and not any(r.get("description") == item["description"] for r in records):
                    records.append(item)
        return records[:24], quality, gaps
    if path.endswith((".yaml", ".yml")) or basename in ("usermanual.yaml", "usermanual.json"):
        data = None
        try:
            if yaml is not None:
                data = yaml.safe_load(body)
            elif body.strip().startswith("{"):
                data = json.loads(body)
        except Exception:
            return [], [], [path + ":invalid_yaml"]
        if isinstance(data, dict) and data.get("schema") == "wellmanifest.usermanual/v1":
            summary = data.get("summary", "")
            if isinstance(summary, str) and summary:
                item = projected_description(doc, summary, "wellmanifest.usermanual/v1", selector="/summary", priority=5, allow_unmapped=True)
                if item:
                    records.append(item)
            for i, q in enumerate(data.get("queries", [])[:MAX_RECORDS]):
                if isinstance(q, dict) and isinstance(q.get("description"), str):
                    cap = q.get("id") or concepts(q["description"])
                    caps = [cap] if isinstance(cap, str) else list(cap)
                    rec = record(doc, q["description"], source_schema="wellmanifest.usermanual/v1",
                                 selector=f"/queries/{i}", capabilities=caps, stage="extract", priority=4,
                                 commands=[q.get("endpoint", "")] if q.get("endpoint") else [])
                    if rec:
                        records.append(rec)
            for i, c in enumerate(data.get("commands", [])[:MAX_RECORDS]):
                if isinstance(c, dict) and isinstance(c.get("description"), str):
                    cap = c.get("id") or concepts(c["description"])
                    caps = [cap] if isinstance(cap, str) else list(cap)
                    rec = record(doc, c["description"], source_schema="wellmanifest.usermanual/v1",
                                 selector=f"/commands/{i}", capabilities=caps, stage="execute", priority=4,
                                 commands=[c.get("endpoint", "")] if c.get("endpoint") else [])
                    if rec:
                        records.append(rec)
            return records[:MAX_RECORDS], quality, gaps
        return records, quality, gaps
    if not path.endswith(".json"):
        return records, quality, gaps
    if doc.get("format") == "nlpbridge-catalog":
        return project_catalog(doc, projected_description, evidence)
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return [], [], [path + ":invalid_json"]
    if basename == "dsl-manifest.json":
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
    elif basename == "manifest.json" or path in (".governance/manifest.json", "manifest.json"):
        if isinstance(data, dict):
            schema = data.get("schema", "new-project.manifest/v1")
            proj = data.get("project", {})
            desc = proj.get("description", "") if isinstance(proj, dict) else ""
            if isinstance(desc, str) and desc:
                domain = proj.get("domain", "") if isinstance(proj, dict) else ""
                item = projected_description(doc, desc, schema, selector="/project/description",
                                             domain=str(domain), priority=4, allow_unmapped=True)
                if item:
                    records.append(item)
            return records, quality, gaps
    elif basename.startswith("intract-"):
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
                context = (description + " " + function["name"].replace("_", " ") + " " + str(module.get("path", "")).replace("_", " ").replace("/", " ")).strip()
                keys = concepts(context) + ["cqrs." + role]
                fn_stage = "execute" if role == "command" else ("validate" if role == "orchestrator" else "extract")
                records.append(record(doc, description, source_schema="code2schema.SchemaIR",
                                      selector=f"/modules/{mi}/functions/{fi}", capabilities=keys,
                                      effects=strings(function.get("side_effects")), stage=fn_stage, priority=3,
                                      target={"reported_file": str(module.get("path", ""))[:300],
                                              "symbol": function["name"][:200], "source_verified": False}))
        if len(modules) > MAX_RECORDS:
            gaps.append(path + ":record_limit")
    elif isinstance(data, dict) and data.get("schema") == "code2llm.projection/v1":
        # Bounded reuse contract (code2llm -f projections): symbol catalog with
        # per-record provenance; no analyzer internals are vendored here.
        entries = data.get("records", [])
        stats = data.get("stats", {})
        producer = data.get("producer", {})
        version = str(producer.get("version", "")) if isinstance(producer, dict) else ""
        if not isinstance(entries, list):
            return [], [], [path + ":invalid_projection_records"]
        for i, entry in enumerate(entries[:MAX_RECORDS]):
            if (not isinstance(entry, dict) or not isinstance(entry.get("symbol"), str)
                    or not isinstance(entry.get("file"), str)):
                gaps.append(path + ":invalid_projection_record")
                continue
            kind = entry.get("kind") if isinstance(entry.get("kind"), str) else "symbol"
            description = f"code2llm {kind}: {entry['symbol']} ({version})".strip()
            records.append(record(doc, description, source_schema="code2llm.projection/v1",
                                  selector=f"/records/{i}",
                                  capabilities=["symbol.search", f"code2llm.{kind}"],
                                  stage="extract", priority=6,
                                  target={"reported_file": entry["file"][:300],
                                          "symbol": entry["symbol"][:200],
                                          "reported_line": entry.get("line"),
                                          "source_verified": False}))
        if len(entries) > MAX_RECORDS or (isinstance(stats, dict) and stats.get("truncated")):
            gaps.append(path + ":record_limit")
    return records, quality, sorted(set(gaps))
