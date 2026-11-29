"""Optional, fail-open uritime-urtlog bridge for subactor-search.

Activates only when ``URTLOG_STATE_DIR`` is set in the environment and the
optional ``urtlog`` package is importable. Zero mandatory runtime dependencies.

Provides:
- Opt-in emission of Liquid D1 reranking decisions (``d1_reranker``) into
  ``UrtLogStore`` and registration of candidate ``operation_uri`` targets into
  ``UnifiedRegistry``.
- Opt-in emission of intent search observations (``search_intents``) and
  projection of discovered ``operation_uri`` hits into ``UnifiedRegistry``.
- Read-only loading of ``UnifiedRegistry`` entries formatted as
  ``candidate_payloads`` ready for ``decision_adapter.d1_reranker()``.
"""

from __future__ import annotations

from datetime import datetime, timezone
import importlib
import logging
import os
from pathlib import Path
import re
from typing import Any

logger = logging.getLogger(__name__)

_URI_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")


def _load_urtlog_module() -> Any | None:
    try:
        return importlib.import_module("urtlog")
    except (ImportError, OSError, AttributeError, RuntimeError):
        return None


def _resolve_state_dir(state_dir: str | Path | None = None) -> Path | None:
    raw = str(state_dir).strip() if state_dir is not None else os.environ.get("URTLOG_STATE_DIR", "").strip()
    if not raw:
        return None
    return Path(raw).expanduser().resolve()


def _now_us() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1_000_000)


def _default_ctx(mod: Any, *, actor: str = "agent:subactor-search") -> Any:
    return mod.AccessContext(
        actor,
        roles=frozenset({"assistant", "search"}),
        groups=frozenset({"ops"}),
        max_sensitivity="internal",
    )


def _register_operation_uri(
    mod: Any,
    client: Any,
    uri: str,
    *,
    project: str = "",
    description: str = "",
    capabilities: list[str] | tuple[str, ...] = (),
) -> bool:
    if not uri or not _URI_SCHEME_RE.match(uri):
        return False
    try:
        triggers = tuple(str(c) for c in capabilities[:8] if c)
        entry = mod.RegistryEntry(
            entry_id=f"search:{uri}",
            kind="uri",
            address=uri,
            owner=project or "subactor-search",
            system=project or "subactor-search",
            description=description[:240] if description else f"Indexed operation URI from {project or 'subactor-search'}",
            effects=("read",),
            triggers=triggers,
            available=True,
            canonical=True,
            revision="observed",
            metadata={"project": project, "source": "semcod/search"},
        )
        client.registry.upsert(entry)
        return True
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError, KeyError) as exc:
        logger.debug("urtlog registry upsert failed for %s: %s", uri, exc)
        return False


def maybe_emit_d1_rerank(
    query_str: str,
    candidate_payloads: list[dict[str, Any]],
    rankings: list[dict[str, Any]],
    *,
    model: str = "d1:3b",
    best_id: str | None = None,
    confidence: float = 0.0,
    state_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Emit a Liquid D1 reranking decision observation into urtlog when enabled."""
    target_dir = _resolve_state_dir(state_dir)
    if target_dir is None:
        return {"emitted": False, "reason": "disabled_or_unavailable"}
    mod = _load_urtlog_module()
    if mod is None:
        return {"emitted": False, "reason": "disabled_or_unavailable"}

    at_us = _now_us()
    event_id = f"search-d1-{at_us}"
    try:
        with mod.UrtClient(target_dir, source="subactor-search", repository="semcod/search") as client:
            top_rankings = [
                {
                    "id": str(r.get("id", "")),
                    "score": float(r.get("score", 0.0)),
                }
                for r in sorted(rankings, key=lambda item: float(item.get("score", 0.0)), reverse=True)[:5]
            ]

            registered_uris = 0
            chosen_uri = ""
            for cand in candidate_payloads:
                cid = str(cand.get("id") or cand.get("project") or cand.get("operation_uri") or "")
                op = str(cand.get("operation_uri") or "")
                if cid and best_id and cid == best_id and op:
                    chosen_uri = op
                if op and _register_operation_uri(
                    mod,
                    client,
                    op,
                    project=str(cand.get("project") or ""),
                    description=str(cand.get("description") or ""),
                    capabilities=cand.get("capabilities") or (),
                ):
                    registered_uris += 1

            record = mod.UrtEventRecord(
                event_id=event_id,
                kind="log",
                source="subactor-search",
                urt=mod.UrtTime(at_us=at_us),
                uri=mod.OperationUri.parse("search://subactor/d1/rerank"),
                inputs=(
                    mod.DataRef(
                        urn=f"urn:uritime:search:d1-query:{at_us}",
                        role="query",
                        sensitivity="internal",
                    ),
                ),
                outputs=(
                    mod.DataRef(
                        urn=f"urn:uritime:search:d1-ranking:{at_us}",
                        role="ranking",
                        sensitivity="internal",
                    ),
                ),
                status="succeeded",
                repository="semcod/search",
                actor="agent:subactor-search",
                sensitivity="internal",
                owner_principal="agent:subactor-search",
                run_id=event_id,
                stage="completed",
                log_type="summary",
                summary=f"D1 rerank ({model}) for query: {query_str[:120]}",
                metadata={
                    "query": query_str[:500],
                    "model": model,
                    "candidate_count": len(candidate_payloads),
                    "best_id": best_id,
                    "chosen_operation_uri": chosen_uri or None,
                    "confidence": round(float(confidence), 4),
                    "top_rankings": top_rankings,
                },
                custody=mod.Custody(
                    commissioned_by="agent:subactor-search",
                    executed_by="agent:subactor-search",
                    recipients=("group:ops", "heyasa"),
                ),
            )
            client.store.append(record)
        return {
            "emitted": True,
            "event_id": event_id,
            "registered_uris": registered_uris,
        }
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError, KeyError) as exc:
        logger.debug("urtlog emit d1 rerank failed: %s", exc)
        return {"emitted": False, "reason": f"emit_failed:{type(exc).__name__}"}


def maybe_emit_intent_search(
    result: dict[str, Any],
    *,
    state_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Emit an intent search observation and register discovered operation URIs."""
    target_dir = _resolve_state_dir(state_dir)
    if target_dir is None:
        return {"emitted": False, "reason": "disabled_or_unavailable"}
    mod = _load_urtlog_module()
    if mod is None:
        return {"emitted": False, "reason": "disabled_or_unavailable"}

    at_us = _now_us()
    event_id = f"search-intent-{at_us}"
    try:
        with mod.UrtClient(target_dir, source="subactor-search", repository="semcod/search") as client:
            results = result.get("results") or []
            registered_uris = 0
            discovered_uris: list[str] = []
            for hit in results[:10]:
                if not isinstance(hit, dict):
                    continue
                match = hit.get("match") or {}
                uri = str(match.get("operation_uri") or "")
                if uri:
                    discovered_uris.append(uri)
                    if _register_operation_uri(
                        mod,
                        client,
                        uri,
                        project=str(hit.get("project") or ""),
                        description=str(match.get("description") or ""),
                        capabilities=match.get("capabilities") or (),
                    ):
                        registered_uris += 1

            dsl_str = str(result.get("dsl") or "")
            status_str = "succeeded" if result.get("status") == "ok" else "unknown"
            record = mod.UrtEventRecord(
                event_id=event_id,
                kind="log",
                source="subactor-search",
                urt=mod.UrtTime(at_us=at_us),
                uri=mod.OperationUri.parse("search://subactor/intent/query"),
                inputs=(
                    mod.DataRef(
                        urn=f"urn:uritime:search:intent-query:{at_us}",
                        role="query",
                        sensitivity="internal",
                    ),
                ),
                outputs=(
                    mod.DataRef(
                        urn=f"urn:uritime:search:intent-result:{at_us}",
                        role="result",
                        sensitivity="internal",
                    ),
                ),
                status=status_str,
                repository="semcod/search",
                actor="agent:subactor-search",
                sensitivity="internal",
                owner_principal="agent:subactor-search",
                run_id=event_id,
                stage="completed",
                log_type="summary",
                summary=f"Intent search ({len(results)} hits): {dsl_str[:120]}",
                metadata={
                    "dsl": dsl_str[:500],
                    "query_uri": str(result.get("uri") or "")[:500],
                    "status": str(result.get("status") or ""),
                    "total_hits": len(results),
                    "discovered_operation_uris": discovered_uris[:10],
                    "rerank_enabled": bool((result.get("retrieval") or {}).get("rerank")),
                },
                custody=mod.Custody(
                    commissioned_by="agent:subactor-search",
                    executed_by="agent:subactor-search",
                    recipients=("group:ops", "heyasa"),
                ),
            )
            client.store.append(record)
        return {
            "emitted": True,
            "event_id": event_id,
            "registered_uris": registered_uris,
        }
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError, KeyError) as exc:
        logger.debug("urtlog emit intent search failed: %s", exc)
        return {"emitted": False, "reason": f"emit_failed:{type(exc).__name__}"}


def _is_expired(expires_at: Any, now: datetime) -> bool:
    if expires_at is None:
        return False
    text = str(expires_at).strip()
    if not text:
        return False
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return True
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc) <= now


def load_urtlog_candidates(
    query_str: str = "",
    *,
    kind: str | None = "uri",
    system: str | None = None,
    limit: int = 32,
    state_dir: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Load available URI/URL/URN entries from UnifiedRegistry as D1 candidate payloads."""
    target_dir = _resolve_state_dir(state_dir)
    if target_dir is None:
        return []
    mod = _load_urtlog_module()
    if mod is None:
        return []

    try:
        ctx = _default_ctx(mod)
        # urtlog >= 0.4.0 excludes kind='uri' rows when only_available=True;
        # query with only_available=False for uri/None and filter observed:/expired locally.
        only_avail = kind not in {None, "uri"}
        with mod.UrtClient(target_dir, source="subactor-search", repository="semcod/search") as client:
            rows = client.registry.search(
                ctx,
                kind=kind,
                system=system,
                only_available=only_avail,
                text=query_str or None,
                limit=max(1, min(int(limit), 64)),
            )
        now = datetime.now(timezone.utc)
        candidates: list[dict[str, Any]] = []
        for row in rows:
            if row.get("kind") == "uri" and str(row.get("entry_id") or "").startswith("observed:"):
                continue
            if _is_expired(row.get("expires_at"), now):
                continue
            address = str(row.get("address") or "")
            if not address:
                continue
            sys_name = str(row.get("system") or "urtlog")
            desc = str(row.get("description") or "")
            triggers = row.get("triggers") or ()
            candidates.append(
                {
                    "id": f"{sys_name}::{address}",
                    "project": sys_name,
                    "operation_uri": address,
                    "description": desc,
                    "capabilities": list(triggers),
                }
            )
        return candidates
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError, KeyError) as exc:
        logger.debug("urtlog load candidates failed: %s", exc)
        return []
