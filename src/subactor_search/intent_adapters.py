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

VERSION = "intent-adapters/v10"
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


def _adapt_readme(doc):
    records = []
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
    return records[:24], [], []


def _adapt_sumd(doc):
    body = doc["body"]
    records = []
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
    return records[:24], [], []


def _adapt_usermanual(doc):
    path, body = doc["path"], doc["body"]
    records = []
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
        return records[:MAX_RECORDS], [], []
    return records, [], []


def _adapt_dsl_manifest(doc, data):
    path = doc["path"]
    records = []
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
        platform = semantics.get("platform") or data.get("platform")
        if isinstance(platform, str) and platform.strip():
            item["platform"] = platform.strip()[:100]
        lic = data.get("license")
        if isinstance(lic, str) and lic.strip():
            item["license"] = lic.strip()[:100]
        divergences = strings(data.get("intentionalDivergences") or data.get("intentional_divergences"))
        if divergences:
            item["intentional_divergences"] = divergences
        records.append(item)
    return records, [], []


def _adapt_project_manifest(doc, data):
    records = []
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
    return records, [], []


def _adapt_intract(doc, data):
    path = doc["path"]
    records = []
    gaps = []
    is_envelope = isinstance(data, dict) and data.get("schema") == "intract.scan/v1"
    rows = data.get("records") if is_envelope else data
    if not isinstance(rows, list):
        return [], [], [path + ":expected_intract_scan_rows"]
    envelope_version = str(data.get("version", "1.0.0"))[:64] if is_envelope else "0.1.0"
    selector_prefix = "/records" if is_envelope else ""
    for i, row in enumerate(rows[:MAX_RECORDS]):
        if not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in ("file", "intent", "scope")):
            gaps.append(path + ":invalid_intract_row")
            continue
        key = row["intent"]
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,99}", key):
            gaps.append(path + ":invalid_intract_intent")
            continue
        row_basis = row.get("basis") if row.get("basis") in ("declared", "inferred") else "declared"
        raw_inputs = strings(row.get("inputs"))
        raw_outputs = strings(row.get("outputs"))
        decl_inputs = raw_inputs if row_basis == "declared" else []
        decl_outputs = raw_outputs if row_basis == "declared" else []
        binding = row.get("source_binding") if isinstance(row.get("source_binding"), dict) else {}
        binding_status = binding.get("status") if binding.get("status") in ("verified", "stale", "missing", "unknown") else "unknown"
        source_verified = bool(binding.get("verified") is True or binding_status == "verified")
        item = record(
            doc,
            key,
            source_schema="intract.scan/v1" if is_envelope else "intract.scan",
            selector=f"{selector_prefix}/{i}",
            capabilities=[key],
            inputs=decl_inputs,
            outputs=decl_outputs,
            effects=strings(row.get("effects")),
            domain=str(row.get("domain", ""))[:200],
            priority=5,
            target={
                "reported_file": row["file"][:300],
                "reported_line": row.get("line"),
                "symbol": str(row.get("name", ""))[:200] if isinstance(row.get("name"), str) else None,
                "symbol_id": str(row.get("symbol_id", ""))[:128] if isinstance(row.get("symbol_id"), str) else None,
                "source_verified": source_verified,
                "binding_status": binding_status,
            },
        )
        item["basis"] = row_basis
        if row_basis == "inferred":
            item["inferred_inputs"] = raw_inputs
            item["inferred_outputs"] = raw_outputs
        item["forbidden"] = strings(row.get("forbidden"))
        item["preconditions"] = strings(row.get("preconditions"))
        item["validators"] = strings(row.get("validators"))
        if isinstance(row.get("contract_hash"), str):
            item["contract_hash"] = row["contract_hash"][:128]
        if isinstance(row.get("source_hash"), str):
            item["source_hash"] = row["source_hash"][:128]
        item["analyzer_version"] = f"intract.scan/{envelope_version}"
        for extra_key in ("platform", "license", "behavioral_tests", "runtime_verification", "original_requirement"):
            if isinstance(row.get(extra_key), str) and row[extra_key].strip():
                item[extra_key] = row[extra_key].strip()[:200]
        if row.get("verified_runtime") is True or row.get("runtime_verification") == "verified":
            item["verified_runtime"] = True
        if row.get("intentional_divergence") is True:
            item["intentional_divergences"] = [key]
        records.append(item)
    if len(rows) > MAX_RECORDS:
        gaps.append(path + ":record_limit")
    return records, [], sorted(set(gaps))


def _adapt_redup(doc, data):
    quality = []
    groups = data.get("groups", [])
    if isinstance(groups, list):
        for i, grp in enumerate(groups[:MAX_RECORDS]):
            if not isinstance(grp, dict):
                continue
            cap = str(grp.get("capability") or grp.get("intent") or "")[:100]
            classification = str(grp.get("classification") or "")[:64]
            quality.append({
                "repository": str(grp.get("repository", "*")),
                "head_sha": grp.get("head_sha"),
                "outcome": classification or "intent_duplication_observation",
                "capability": cap,
                "intentional_divergence": bool(grp.get("intentional_divergence") or classification == "intentional_divergence"),
                "authority": "advisory_only",
                "evidence": evidence(doc, f"/groups/{i}"),
            })
    return [], quality, []


def _adapt_comparison(doc, data):
    quality = []
    pairs = data.get("pairs", [])
    if isinstance(pairs, list):
        for i, pair in enumerate(pairs[:MAX_RECORDS]):
            if not isinstance(pair, dict):
                continue
            cap = str(pair.get("capability") or "")[:100]
            quality.append({
                "repository": str(pair.get("rightRepository") or pair.get("leftRepository") or "*"),
                "head_sha": (pair.get("rightProvenance") or {}).get("revision"),
                "outcome": str(pair.get("compatibility") or "unknown"),
                "capability": cap,
                "intentional_divergence": bool(pair.get("preservedIntentionalDivergence")),
                "authority": "advisory_only",
                "evidence": evidence(doc, f"/pairs/{i}"),
            })
    return [], quality, []


def _adapt_reflex(doc, data):
    path = doc["path"]
    quality = []
    gaps = []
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
    return [], quality, sorted(set(gaps))


def _adapt_schema_ir(doc, data):
    path = doc["path"]
    records = []
    gaps = []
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
    return records, [], sorted(set(gaps))


def _adapt_projection(doc, data):
    path = doc["path"]
    records = []
    gaps = []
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
    return records, [], sorted(set(gaps))


def adapt(doc):
    """Return records, quality observations and explicit projection gaps."""
    path, body = doc["path"], doc["body"]
    basename = path.rsplit("/", 1)[-1]
    if path.lower() == "readme.md":
        return _adapt_readme(doc)
    if basename.lower() == "sumd.md":
        return _adapt_sumd(doc)
    if path.endswith((".yaml", ".yml")) or basename in ("usermanual.yaml", "usermanual.json"):
        return _adapt_usermanual(doc)
    if not path.endswith(".json"):
        return [], [], []
    if doc.get("format") == "nlpbridge-catalog":
        return project_catalog(doc, projected_description, evidence)
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return [], [], [path + ":invalid_json"]
    if basename == "dsl-manifest.json":
        return _adapt_dsl_manifest(doc, data)
    if basename == "manifest.json" or path in (".governance/manifest.json", "manifest.json"):
        return _adapt_project_manifest(doc, data)
    if basename.startswith("intract-") or (isinstance(data, dict) and data.get("schema") == "intract.scan/v1"):
        return _adapt_intract(doc, data)
    if isinstance(data, dict) and data.get("schema") == "redup.intent-duplication/v1":
        return _adapt_redup(doc, data)
    if isinstance(data, dict) and data.get("schemaVersion") == "t2c.capability-comparison/v1":
        return _adapt_comparison(doc, data)
    if isinstance(data, dict) and data.get("schema") == "reflex.analysis/v1":
        return _adapt_reflex(doc, data)
    if isinstance(data, dict) and isinstance(data.get("system"), dict) and data["system"].get("type") == "code2schema":
        return _adapt_schema_ir(doc, data)
    if isinstance(data, dict) and data.get("schema") == "code2llm.projection/v1":
        return _adapt_projection(doc, data)
    return [], [], []


def adapt_code_intents_to_records(schema_ir, repo_name=""):
    """Convert code2schema SchemaIR dictionary into a list of normalized intent records.

    Each record contains function symbol, CQRS role, docstring/description,
    inferred capability tags, side effects, stage, and source file location.
    """
    if not isinstance(schema_ir, dict):
        return []
    modules = schema_ir.get("modules", [])
    if not isinstance(modules, list):
        return []

    records = []
    for module in modules:
        if not isinstance(module, dict):
            continue
        mod_path = str(module.get("path", ""))
        functions = module.get("functions", [])
        if not isinstance(functions, list):
            continue
        for fn in functions:
            if not isinstance(fn, dict) or not isinstance(fn.get("name"), str):
                continue
            name = fn["name"]
            raw_role = fn.get("role", "unknown")
            role = raw_role.value if hasattr(raw_role, "value") else str(raw_role)
            docstring = fn.get("docstring") or ""
            desc = docstring if docstring else name
            ctx = f"{desc} {name.replace('_', ' ')} {mod_path.replace('_', ' ').replace('/', ' ')}".strip()
            caps = concepts(ctx) + [f"cqrs.{role}"]
            stage = "execute" if role == "command" else ("validate" if role == "orchestrator" else "extract")
            effects = [s.value if hasattr(s, "value") else str(s) for s in fn.get("side_effects", [])]
            records.append({
                "name": name,
                "description": desc,
                "role": role,
                "stage": stage,
                "capabilities": caps,
                "repo": repo_name,
                "file": mod_path,
                "line": fn.get("line", 1),
                "side_effects": effects,
                "is_async": bool(fn.get("is_async", False)),
                "calls": fn.get("calls", []),
            })
            if len(records) >= MAX_RECORDS:
                break
        if len(records) >= MAX_RECORDS:
            break
    return records

