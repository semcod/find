"""Calibrated capability exemplar selection and improvement gap policy.

Operates strictly read-only over indexed intent projections (`intract.scan/v1`,
`wellmanifest.dsl/manifest/v1`, `code2schema.SchemaIR`, `t2c.capability-comparison/v1`,
`redup.intent-duplication/v1`, and `Diagit` HEAD currentness). Never computes a
scalar maturity score or mutates target repositories.
"""
from fnmatch import fnmatch
import hashlib
import json
from pathlib import Path
import re
import time

from .intent_adapters import VERSION as ADAPTER_VERSION
from .storage import connect

POLICY_SCHEMA = "subactor.search/exemplar-gap-policy/v1"
POLICY_VERSION = "exemplar-gap-policy/v1"
PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

AXIS_RANKS = {
    "declaration": {"unknown": 0, "inferred": 1, "declared": 2, "verified": 3},
    "implementation": {"unknown": 0, "configuration_only": 1, "observed": 2, "verified": 3},
    "behavioral_tests": {"unknown": 0, "missing": 1, "present": 2, "verified": 3},
    "runtime_verification": {"unknown": 0, "failed": 1, "unverified": 2, "verified": 3},
}

EFFECT_LEVELS = {
    "pure": 0,
    "none": 0,
    "read": 1,
    "read-only": 1,
    "write": 2,
    "controlled-effects": 3,
    "effects": 3,
    "system-effects": 4,
}

DECLARED_SCHEMAS = {
    "intract.scan/v1",
    "intract.scan",
    "wellmanifest.dsl/manifest/v1",
    "nlpbridge.operation",
    "wellmanifest.usermanual/v1",
}

IMPL_SCHEMAS = {
    "intract.scan/v1",
    "intract.scan",
    "code2schema.SchemaIR",
    "code2llm.projection/v1",
}

CONFIG_SCHEMAS = {
    "wellmanifest.dsl/manifest/v1",
    "new-project.manifest/v1",
    "new-project.governance/v2",
    "wellmanifest.usermanual/v1",
    "package-description/v1",
    "readme.declaration",
    "sumd.declaration",
}


def validate_named_cohort(cohort) -> list[str]:
    if not isinstance(cohort, (list, tuple, set)):
        raise ValueError("cohort musi być jawnie nazwaną listą repozytoriów (owner/repo).")
    cleaned = []
    seen = set()
    for item in cohort:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("Każdy element cohort musi być niepustym identyfikatorem owner/repo.")
        val = item.strip()
        if "*" in val or "?" in val or not PROJECT_ID_RE.fullmatch(val):
            raise ValueError(f"Pilot wymaga jawnie nazwanych repozytoriów bez wieloznaczników: '{val}'")
        if val not in seen:
            seen.add(val)
            cleaned.append(val)
    if len(cleaned) < 2:
        raise ValueError("Porównanie kohorty wymaga co najmniej 2 różnych, jawnie nazwanych repozytoriów.")
    return sorted(cleaned)


def _first_fact_value(facts: list[dict], keys: set[str]) -> str | None:
    for fact in facts:
        if str(fact.get("key", "")).lower() in keys:
            val = str(fact.get("value", "")).strip()
            if val:
                return val
    return None


def _first_record_field(records: list[dict], key: str) -> str | None:
    for rec in records:
        val = rec.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _extract_profile_meta(profile: dict, records: list[dict]) -> dict:
    facts = profile.get("facts", [])
    license_val = _first_fact_value(facts, {"license"}) or _first_record_field(records, "license")
    platform_val = (
        _first_fact_value(facts, {"platform", "runtime", "requires-python"})
        or _first_record_field(records, "platform")
    )
    return {
        "license": license_val or "unknown",
        "platform": (platform_val or "agnostic").lower(),
    }


def _record_is_stale(rec: dict) -> str | None:
    target = rec.get("target")
    if isinstance(target, dict) and target.get("binding_status") == "stale":
        return "intract_source_binding_stale"
    rec_hash = rec.get("source_hash")
    if isinstance(rec_hash, str) and rec_hash.startswith("stale:"):
        return "stale_source_hash"
    return None


def _check_staleness(head: str | None, coverage: dict, quality: list[dict], records: list[dict]) -> tuple[bool, str]:
    gaps = coverage.get("gaps", []) if isinstance(coverage, dict) else []
    if "head_unavailable" in gaps:
        return True, "head_unavailable"
    for rec in records:
        reason = _record_is_stale(rec)
        if reason:
            return True, reason
    if head and any(isinstance(q, dict) and q.get("head_sha") and q.get("head_sha") != head for q in quality):
        return True, "quality_event_head_mismatch"
    return False, "current"


def _resolve_declaration_axis(records: list[dict]) -> str:
    for r in records:
        target = r.get("target") if isinstance(r.get("target"), dict) else {}
        if r.get("basis") == "declared" and target.get("source_verified") is True:
            return "verified"
    for r in records:
        if r.get("basis") == "declared" and (r.get("inputs") or r.get("outputs") or r.get("source_schema") in DECLARED_SCHEMAS):
            return "declared"
    for r in records:
        if r.get("basis") in ("inferred", "analyzer_report") or r.get("inferred_inputs") or r.get("inferred_outputs") or r.get("source_schema") in CONFIG_SCHEMAS:
            return "inferred"
    return "unknown"


def _resolve_implementation_axis(records: list[dict]) -> str:
    for r in records:
        target = r.get("target") if isinstance(r.get("target"), dict) else {}
        if r.get("source_schema") in IMPL_SCHEMAS and target.get("source_verified") is True:
            return "verified"
    for r in records:
        target = r.get("target") if isinstance(r.get("target"), dict) else {}
        if r.get("source_schema") in IMPL_SCHEMAS and bool(target.get("reported_file")):
            return "observed"
    if any(r.get("source_schema") in CONFIG_SCHEMAS for r in records):
        return "configuration_only"
    return "unknown"


def _resolve_tests_axis(records: list[dict], impl_axis: str) -> str:
    explicit = {r.get("behavioral_tests") for r in records}
    has_validators = any(bool(r.get("validators")) for r in records)
    if "verified" in explicit or (has_validators and impl_axis == "verified"):
        return "verified"
    if "present" in explicit or has_validators:
        return "present"
    if "missing" in explicit:
        return "missing"
    return "unknown"


def _resolve_runtime_axis(records: list[dict], coverage: dict, quality: list[dict]) -> str:
    explicit = {r.get("runtime_verification") for r in records}
    if "failed" in explicit or any(isinstance(q, dict) and q.get("outcome") in ("failed", "failure", "error") for q in quality):
        return "failed"
    if "verified" in explicit or any(r.get("verified_runtime") is True for r in records) or coverage.get("runtime_verified") is True:
        return "verified"
    if "unverified" in explicit:
        return "unverified"
    return "unknown"


def _compute_evidence_vector(records: list[dict], coverage: dict, quality: list[dict]) -> dict[str, str]:
    impl_axis = _resolve_implementation_axis(records)
    return {
        "declaration": _resolve_declaration_axis(records),
        "implementation": impl_axis,
        "behavioral_tests": _resolve_tests_axis(records, impl_axis),
        "runtime_verification": _resolve_runtime_axis(records, coverage, quality),
    }


def _values_match_pattern(values: list[str], pattern: str) -> bool:
    pat = pattern.lower()
    return any(fnmatch(v.lower(), pat) or fnmatch(pat, v.lower()) for v in values)


def _match_io(records: list[dict], direction: str, expected: str | None, io_mode: str) -> tuple[bool, str]:
    decl_vals = [v for r in records if r.get("basis") == "declared" for v in r.get(direction, [])]
    inf_vals = [v for r in records for v in r.get("inferred_" + direction, [])]
    inf_vals.extend(v for r in records if r.get("basis") != "declared" for v in r.get(direction, []))
    if not expected:
        if decl_vals:
            return True, "declared"
        if inf_vals:
            return (io_mode != "declared"), "inferred"
        return True, "unspecified"
    if _values_match_pattern(decl_vals, expected):
        return True, "declared"
    if io_mode != "declared" and _values_match_pattern(inf_vals, expected):
        return True, "inferred"
    return False, "unmatched"


def _matches_accepted_intent(records: list[dict], accepted_intent: str) -> bool:
    needle = accepted_intent.strip().lower()
    for r in records:
        haystack = " ".join([
            str(r.get("description", "")),
            str(r.get("domain", "")),
            str(r.get("original_requirement", "")),
            " ".join(r.get("capabilities", [])),
        ]).lower()
        if needle in haystack:
            return True
    return False


def _check_effect_constraints(records: list[dict], effect: str | None, max_effect: str | None) -> list[str]:
    failures = []
    all_effects = sorted({eff for r in records for eff in r.get("effects", [])})
    all_forbidden = {f for r in records for f in r.get("forbidden", [])}
    if any(eff in all_forbidden for eff in all_effects):
        failures.append("forbidden_effect_violation")
    if effect and not _values_match_pattern(all_effects, effect):
        failures.append(f"effect_mismatch:{effect}")
    if max_effect:
        limit_lvl = EFFECT_LEVELS.get(max_effect.lower(), 3)
        cur_lvl = max((EFFECT_LEVELS.get(e.lower(), 3) for e in all_effects), default=0)
        if cur_lvl > limit_lvl:
            failures.append(f"max_effect_exceeded:{max_effect}")
    return failures


def _check_env_constraints(meta: dict, platform: str | None, license_constraint: str | None) -> list[str]:
    failures = []
    if platform and platform.lower() != "agnostic":
        cand_plat = meta["platform"]
        if cand_plat != "agnostic" and not fnmatch(cand_plat, platform.lower()):
            failures.append(f"platform_mismatch:{cand_plat}!={platform.lower()}")
    if license_constraint:
        cand_lic = meta["license"].lower()
        if cand_lic == "unknown" or not fnmatch(cand_lic, license_constraint.lower()):
            failures.append(f"license_mismatch:{meta['license']}!={license_constraint}")
    return failures


def _check_constraints(
    records: list[dict],
    meta: dict,
    original_req: dict,
) -> tuple[bool, list[str], dict]:
    io_mode = original_req["io_mode"]
    in_ok, in_basis = _match_io(records, "inputs", original_req["input"], io_mode)
    out_ok, out_basis = _match_io(records, "outputs", original_req["output"], io_mode)
    reasons = []
    if not in_ok:
        reasons.append(f"input_mismatch:{original_req['input']}:{io_mode}")
    if not out_ok:
        reasons.append(f"output_mismatch:{original_req['output']}:{io_mode}")
    if io_mode == "declared" and not any(r.get("basis") == "declared" for r in records):
        reasons.append("inferred_only_rejected_by_declared_io_policy")
    if original_req["accepted_intent"] and not _matches_accepted_intent(records, original_req["accepted_intent"]):
        reasons.append(f"accepted_intent_mismatch:{original_req['accepted_intent']}")
    reasons.extend(_check_effect_constraints(records, original_req["effect"], original_req["max_effect"]))
    platform_req = original_req["platform"] if original_req["platform"] != "agnostic" else None
    license_req = original_req["license"] if original_req["license"] != "*" else None
    reasons.extend(_check_env_constraints(meta, platform_req, license_req))
    return len(reasons) == 0, reasons, {"input_basis": in_basis, "output_basis": out_basis}


def _vector_tuple(vec: dict[str, str]) -> tuple[int, int, int, int]:
    return (
        AXIS_RANKS["declaration"].get(vec["declaration"], 0),
        AXIS_RANKS["implementation"].get(vec["implementation"], 0),
        AXIS_RANKS["behavioral_tests"].get(vec["behavioral_tests"], 0),
        AXIS_RANKS["runtime_verification"].get(vec["runtime_verification"], 0),
    )


def _dominates(vec_a: dict[str, str], vec_b: dict[str, str]) -> bool:
    ta, tb = _vector_tuple(vec_a), _vector_tuple(vec_b)
    return all(a >= b for a, b in zip(ta, tb)) and any(a > b for a, b in zip(ta, tb))


def _side_has_divergence(capability: str, side: dict) -> bool:
    for rec in side.get("records", []):
        if capability in (rec.get("intentional_divergences") or []):
            return True
        for m in rec.get("mappings") or []:
            if isinstance(m, dict) and m.get("relation") in ("complement", "intentional-divergence", "distinct-scope"):
                return True
    for q in side.get("quality", []):
        if isinstance(q, dict) and q.get("intentional_divergence") is True:
            if not q.get("capability") or q.get("capability") == capability:
                return True
    return False


def _has_intentional_difference(capability: str, cand: dict, exemplar: dict) -> bool:
    return _side_has_divergence(capability, cand) or _side_has_divergence(capability, exemplar)


def _primary_reference(project_path: str, records: list[dict]) -> dict:
    best = sorted(records, key=lambda r: (r.get("priority", 0), r.get("basis") == "declared"), reverse=True)[0]
    ev = best.get("evidence", {})
    rel_path = ev.get("path", "")
    line_start = ev.get("line_start", 1)
    uri = ev.get("uri") or ((Path(project_path) / rel_path).as_uri() + f"#L{line_start}" if project_path and rel_path else "")
    return {
        "path": rel_path,
        "uri": uri,
        "line_start": line_start,
        "line_end": ev.get("line_end", line_start),
        "selector": ev.get("selector", ""),
        "sha256": best.get("source_hash") or ev.get("sha256", ""),
        "target": best.get("target"),
    }


def _compute_deltas(ex_vec: dict[str, str], target: dict) -> list[str]:
    tg_vec = target["evidence_vector"]
    deltas = [
        f"{axis}: {ex_vec[axis]} -> {tg_vec[axis]}"
        for axis in ("declaration", "implementation", "behavioral_tests", "runtime_verification")
        if AXIS_RANKS[axis].get(ex_vec[axis], 0) > AXIS_RANKS[axis].get(tg_vec[axis], 0)
    ]
    if target.get("stale"):
        deltas.append(f"currentness: current -> stale ({target.get('stale_reason')})")
    deltas.extend(f"constraint: {reason}" for reason in target.get("constraint_failures", []))
    return deltas


def _build_gap_record(capability: str, exemplar: dict, target: dict, original_requirement: dict) -> dict:
    deltas = _compute_deltas(exemplar["evidence_vector"], target)
    intentional = _has_intentional_difference(capability, target, exemplar)
    src_ref = exemplar["primary_reference"]
    tgt_ref = target["primary_reference"]
    analyzer_versions = sorted({
        r.get("analyzer_version") or ADAPTER_VERSION
        for r in target.get("records", []) + exemplar.get("records", [])
    })
    explanation = (
        f"Intentional architectural/DSL difference preserved between '{exemplar['project']}' and '{target['project']}' for capability '{capability}'."
        if intentional
        else (
            f"Repository '{target['project']}' trails Pareto exemplar '{exemplar['project']}' on capability '{capability}': "
            + (", ".join(deltas) if deltas else "dominated on evidence vector")
            + "."
        )
    )
    payload_id = {
        "capability": capability,
        "source_repository": exemplar["project"],
        "target_repository": target["project"],
        "source_revision": exemplar["head"],
        "target_revision": target["head"],
        "source_hash": src_ref["sha256"],
        "target_hash": tgt_ref["sha256"],
        "policy_version": POLICY_VERSION,
    }
    gap_id = "GAP-" + hashlib.sha256(json.dumps(payload_id, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    return {
        "id": gap_id,
        "capability": capability,
        "status": "intentional_difference_preserved" if intentional else "actionable_gap",
        "intentional_difference": intentional,
        "source_repository": exemplar["project"],
        "target_repository": target["project"],
        "source_revision": exemplar["head"],
        "target_revision": target["head"],
        "source_hash": src_ref["sha256"],
        "target_hash": tgt_ref["sha256"],
        "analyzer_version": ",".join(analyzer_versions),
        "policy_version": POLICY_VERSION,
        "coverage": target["coverage"],
        "dimension_deltas": deltas,
        "explanation": explanation,
        "original_requirement": original_requirement,
        "source_reference": src_ref,
        "target_reference": tgt_ref,
        "source_evidence_vector": exemplar["evidence_vector"],
        "target_evidence_vector": target["evidence_vector"],
    }


def _fetch_cohort_rows(db_path, named_cohort: list[str], capability: str) -> tuple[dict, dict]:
    db = connect(db_path)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='intent_records'").fetchone():
            raise ValueError("Brak indeksu intencji. Uruchom: subactor-search index-intents")
        proj_rows = {}
        by_project: dict[str, list[dict]] = {pid: [] for pid in named_cohort}
        for pid in named_cohort:
            prow = db.execute("SELECT * FROM intent_projects WHERE id = ?", (pid,)).fetchone()
            if prow is not None:
                proj_rows[pid] = prow
            rec_rows = db.execute(
                "SELECT body FROM intent_records WHERE project = ? ORDER BY priority DESC, id ASC",
                (pid,),
            ).fetchall()
            for r in rec_rows:
                body = json.loads(r["body"])
                if capability in body.get("capabilities", []):
                    by_project[pid].append(body)
        return proj_rows, by_project
    finally:
        db.close()


def _evaluate_candidate(pid: str, prow, records: list[dict], original_requirement: dict) -> dict:
    profile = json.loads(prow["profile"])
    coverage = json.loads(prow["coverage"])
    quality = json.loads(prow["quality"])
    head = prow["head"] or "unknown"
    meta = _extract_profile_meta(profile, records)
    is_stale, stale_reason = _check_staleness(prow["head"], coverage, quality, records)
    vec = _compute_evidence_vector(records, coverage, quality)
    ok_constraints, constraint_failures, io_summary = _check_constraints(records, meta, original_requirement)
    return {
        "project": pid,
        "head": head,
        "indexed_at": prow["indexed_at"],
        "evidence_vector": vec,
        "io_summary": io_summary,
        "platform": meta["platform"],
        "license": meta["license"],
        "stale": is_stale,
        "stale_reason": stale_reason if is_stale else None,
        "constraints_satisfied": ok_constraints,
        "constraint_failures": constraint_failures,
        "coverage": coverage,
        "primary_reference": _primary_reference(prow["path"], records),
        "records": records,
        "quality": quality,
    }


def _select_pareto_frontier(candidates: list[dict]) -> list[dict]:
    eligible = [
        c for c in candidates
        if not c["stale"]
        and c["constraints_satisfied"]
        and c["evidence_vector"]["declaration"] in ("declared", "verified")
        and c["evidence_vector"]["implementation"] in ("observed", "verified")
    ]
    frontier = [
        cand for cand in eligible
        if not any(
            _dominates(other["evidence_vector"], cand["evidence_vector"])
            for other in eligible
            if other["project"] != cand["project"]
        )
    ]
    frontier.sort(key=lambda c: c["project"])
    return frontier


def select_capability_exemplars(
    db_path,
    capability: str,
    cohort: list[str] | tuple[str, ...],
    *,
    accepted_intent: str | None = None,
    input_type: str | None = None,
    output_type: str | None = None,
    io: str = "declared",
    effect: str | None = None,
    max_effect: str | None = None,
    platform: str | None = None,
    license_constraint: str | None = None,
) -> dict:
    """Select Pareto capability exemplars and explain improvement gaps across a named cohort."""
    start = time.perf_counter()
    if not isinstance(capability, str) or not capability.strip() or "*" in capability or "?" in capability:
        raise ValueError("Wymagany jawny identyfikator capability bez wieloznaczników.")
    capability = capability.strip()
    if io not in ("declared", "inferred"):
        raise ValueError("io = declared|inferred")
    named_cohort = validate_named_cohort(cohort)
    original_requirement = {
        "capability": capability,
        "accepted_intent": accepted_intent,
        "input": input_type,
        "output": output_type,
        "io_mode": io,
        "effect": effect,
        "max_effect": max_effect,
        "platform": platform or "agnostic",
        "license": license_constraint or "*",
    }

    proj_rows, by_project = _fetch_cohort_rows(db_path, named_cohort, capability)
    candidates, rejected_stale, unmatched_projects = [], [], []
    for pid in named_cohort:
        records = by_project.get(pid, [])
        if not records or pid not in proj_rows:
            unmatched_projects.append(pid)
            continue
        cand = _evaluate_candidate(pid, proj_rows[pid], records, original_requirement)
        if cand["stale"]:
            rejected_stale.append({
                "project": pid,
                "head": cand["head"],
                "reason": cand["stale_reason"],
                "evidence_sha256": cand["primary_reference"]["sha256"],
            })
        candidates.append(cand)

    pareto_exemplars = _select_pareto_frontier(candidates) if candidates else []
    exemplar_ids = {c["project"] for c in pareto_exemplars}
    gaps = []
    for cand in candidates:
        if pareto_exemplars and cand["project"] not in exemplar_ids:
            dom = [ex for ex in pareto_exemplars if _dominates(ex["evidence_vector"], cand["evidence_vector"])]
            gaps.append(_build_gap_record(capability, dom[0] if dom else pareto_exemplars[0], cand, original_requirement))

    pub = lambda c: {k: v for k, v in c.items() if k not in ("records", "quality")}
    status = "no_capability_match" if not candidates else ("ok" if pareto_exemplars else "no_exemplar")
    return {
        "schema": POLICY_SCHEMA,
        "policy_version": POLICY_VERSION,
        "analyzer_version": ADAPTER_VERSION,
        "status": status,
        "capability": capability,
        "cohort": named_cohort,
        "original_requirement": original_requirement,
        "scalar_maturity_score_used": False,
        "deterministic_tie_order": True,
        "mutates_source": False,
        "pareto_exemplars": [pub(c) for c in pareto_exemplars],
        "candidates": [pub(c) for c in candidates],
        "rejected_stale": rejected_stale,
        "unmatched_projects": unmatched_projects,
        "gaps": gaps,
        "elapsed_ms": round((time.perf_counter() - start) * 1000, 3),
    }


def format_exemplars_toon(report: dict) -> str:
    """Format capability exemplar & gap report into Token-Oriented Object Notation (TOON)."""
    lines = [
        f"# toon: {report.get('schema', POLICY_SCHEMA)} | status: {report.get('status')} | cap: {report.get('capability')}",
        f"COHORT: [{', '.join(report.get('cohort', []))}]",
        f"EXEMPLARS[{len(report.get('pareto_exemplars', []))}]:",
    ]
    for ex in report.get("pareto_exemplars", []):
        v = ex.get("evidence_vector", {})
        lines.append(
            f"  - {ex['project']}@{ex.get('head', '')[:12]} "
            f"[decl={v.get('declaration')}, impl={v.get('implementation')}, "
            f"tests={v.get('behavioral_tests')}, rt={v.get('runtime_verification')}]"
        )
    for st in report.get("rejected_stale", []):
        lines.append(f"  - STALE {st['project']}: {st['reason']}")
    for g in report.get("gaps", []):
        lines.append(f"  - GAP {g['target_repository']} <- {g['source_repository']} ({g['status']}): {g['explanation']}")
    return "\n".join(lines)
