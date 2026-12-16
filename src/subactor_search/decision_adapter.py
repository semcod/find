"""Optional local System One reranking for Semcod Find.

D1 2B is reached through the loopback OQLLM gate (``/v1/systemone`` on
``127.0.0.1:11434``, routed to llama.cpp). ``URTLOG_D1_2B_URL`` overrides the
origin. The retired D1 3B model is no longer accepted.
"""

from __future__ import annotations

import json
import logging
import math
import os
import urllib.request
from urllib.parse import urlsplit
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_DECISION_MODEL = "d1:2b"
SUPPORTED_DECISION_MODELS = frozenset({DEFAULT_DECISION_MODEL})
# OQLLM gate; never the private raw Ollama (:11433) or raw llama-server (:18862).
DEFAULT_OQLLM_ORIGIN = "http://127.0.0.1:11434"
MAX_DECISION_CANDIDATES = 64


class DecisionUnavailableError(RuntimeError):
    """Raised when local decision inference is unreachable, times out, or fails validation."""


def _try_import_subllm():
    """Use the installed SDK when available."""
    try:
        import subllm.decisions  # type: ignore
    except ImportError:
        return None
    return subllm.decisions


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _loopback_origin(model: str, base_url: str | None) -> str:
    if base_url is None:
        base_url = os.environ.get("URTLOG_D1_2B_URL") or DEFAULT_OQLLM_ORIGIN
    try:
        parsed = urlsplit(base_url)
        if (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
                and parsed.username is None and parsed.password is None and parsed.port
                and parsed.path in {"", "/"} and not parsed.query and not parsed.fragment):
            host = "[::1]" if parsed.hostname == "::1" else parsed.hostname
            return f"http://{host}:{parsed.port}"
    except ValueError:
        pass
    raise DecisionUnavailableError("D1 requires a loopback HTTP origin with an explicit port")


def _choice_scores(raw, model, criteria):
    if (not isinstance(raw, dict) or raw.get("error") or raw.get("model") != model
            or not isinstance(raw.get("answers"), dict)):
        raise DecisionUnavailableError("Unexpected System One provider")
    answer = raw["answers"].get("candidate_choice")
    if not isinstance(answer, dict) or answer.get("type") != "choice":
        raise DecisionUnavailableError("Expected a candidate choice")
    probs, best = answer.get("probabilities"), answer.get("choice")
    if (not isinstance(probs, dict) or set(probs) != set(criteria)
            or not isinstance(best, str) or best not in probs
            or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in probs.values())
            or not math.isclose(sum(probs.values()), 1.0, abs_tol=0.01)
            or any(v >= probs[best] for k, v in probs.items() if k != best)):
        raise DecisionUnavailableError("Invalid or ambiguous candidate probabilities")
    confidence = answer.get("confidence", probs[best])
    if type(confidence) not in (float, int) or not 0 <= confidence <= 1:
        raise DecisionUnavailableError("Invalid decision confidence")
    return best, probs, confidence


def format_candidate_criteria(
    candidate_payloads: list[dict[str, Any]],
    max_candidates: int = MAX_DECISION_CANDIDATES,
) -> dict[str, str]:
    """Format candidate payloads into clean, bounded criteria for choice questions."""
    criteria: dict[str, str] = {}
    for c in candidate_payloads[:max_candidates]:
        cid = str(c.get("id") or c.get("project") or c.get("operation_uri") or "")
        if not cid:
            continue
        parts: list[str] = []
        proj = c.get("project")
        if proj:
            parts.append(f"[{proj}]")
        uri = c.get("operation_uri")
        if uri:
            parts.append(str(uri))
        desc = c.get("description")
        if desc:
            clean_desc = " ".join(str(desc).split())
            parts.append(clean_desc[:200])
        caps = c.get("capabilities")
        if isinstance(caps, (list, tuple)) and caps:
            parts.append(f"caps: {','.join(str(x) for x in caps[:4])}")

        val = " | ".join(parts).strip()
        criteria[cid] = (val or cid)[:400]
    return criteria


def build_choice_question(
    query_str: str,
    candidate_payloads: list[dict[str, Any]],
    max_candidates: int = MAX_DECISION_CANDIDATES,
) -> dict[str, Any]:
    """Construct a typed single-choice question dictionary for subllm.decide."""
    criteria = format_candidate_criteria(candidate_payloads, max_candidates=max_candidates)
    if len(criteria) < 2:
        raise ValueError("Choice questions require at least 2 distinct candidate criteria")
    prompt = f"Select the single most relevant operation or tool to fulfill the query: '{query_str}'"
    return {
        "candidate_choice": {
            "type": "choice",
            "instructions": prompt[:500],
            "criteria": criteria,
        }
    }


def _direct_loopback_decide(
    query_str: str,
    questions: dict[str, Any],
    model: str = DEFAULT_DECISION_MODEL,
    base_url: str | None = None,
    timeout_s: float = 15.0,
) -> dict[str, Any]:
    """Query System One without proxying or following redirects."""
    url = _loopback_origin(model, base_url) + "/v1/systemone"
    payload = {"model": model, "questions": questions, "state": query_str}
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    with opener.open(req, timeout=timeout_s) as resp:
        return json.loads(resp.read(1048576).decode("utf-8"))


def d1_reranker(
    query_str: str,
    candidate_payloads: list[dict[str, Any]],
    model: str = DEFAULT_DECISION_MODEL,
    timeout_s: float = 15.0,
    base_url: str | None = None,
) -> list[dict[str, Any]]:
    """Rerank candidates using local Liquid D1 typed decision logprobs.

    Returns candidate ranking dictionaries compatible with `validate_rerank_output`.
    Raises DecisionUnavailableError on connection failures, timeouts, or format issues.
    """
    if not candidate_payloads:
        return []

    if len(candidate_payloads) == 1:
        c = candidate_payloads[0]
        cid = str(c.get("id") or c.get("project") or c.get("operation_uri") or "")
        return [{"id": cid, "score": 1.0, "reason": "Single candidate automatic selection"}]

    questions = build_choice_question(query_str, candidate_payloads)

    if model not in SUPPORTED_DECISION_MODELS:
        raise DecisionUnavailableError("Unsupported D1 model")
    # Always pin an explicit OQLLM loopback origin so no transport falls back
    # to a raw Ollama default.
    base_url = _loopback_origin(model, base_url)
    subllm_dec = _try_import_subllm()
    raw = None
    if subllm_dec is not None:
        try:
            resolved_model = subllm_dec.resolve_decision_model(model)
            raw = subllm_dec.decide(
                state={"query": query_str, "context": "semcod-search"},
                questions=questions,
                model=resolved_model,
                base_url=base_url,
                timeout_seconds=timeout_s,
                application="semcod-search",
                function="candidate-reranking",
            )
        except Exception as exc:
            logger.debug("subllm.decide failed, attempting direct loopback fallback: %s", exc)

    if raw is None:
        try:
            raw = _direct_loopback_decide(
                query_str=query_str,
                questions=questions,
                model=model,
                base_url=base_url,
                timeout_s=timeout_s,
            )
        except Exception as exc:
            logger.debug("Direct loopback decision failed: %s", exc)
            raise DecisionUnavailableError(f"d1 decision inference failed: {exc}") from exc

    best_id, probs, conf = _choice_scores(raw, model, questions["candidate_choice"]["criteria"])

    rankings: list[dict[str, Any]] = []
    for c in candidate_payloads:
        cid = str(c.get("id") or c.get("project") or c.get("operation_uri") or "")
        prob = float(probs.get(cid, 0.0))
        score = round(max(0.0, min(1.0, prob)), 4)
        is_best = bool(cid and cid == best_id)
        reason = f"{model} logprob choice score={score:.4f} (best={is_best}, conf={conf:.3f})"
        rankings.append({
            "id": cid,
            "score": score,
            "reason": reason[:280],
        })

    try:
        from .urtlog_bridge import maybe_emit_d1_rerank

        maybe_emit_d1_rerank(
            query_str=query_str,
            candidate_payloads=candidate_payloads,
            rankings=rankings,
            model=model,
            best_id=str(best_id) if best_id else None,
            confidence=conf,
        )
    except Exception:
        pass

    return rankings
