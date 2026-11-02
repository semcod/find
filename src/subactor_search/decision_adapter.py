"""Liquid D1 System One decision reranker adapter for subactor_search.

Provides typed multiple-choice decision inference leveraging fast local SLMs
(specifically Liquid AI D1:3B / LFM2.5) via Ollama's /v1/systemone API and the
shared subactor/subllm SDK.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_DECISION_MODEL = "d1:3b"
MAX_DECISION_CANDIDATES = 64


class DecisionUnavailableError(RuntimeError):
    """Raised when local decision inference is unreachable, times out, or fails validation."""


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


def d1_reranker(
    query_str: str,
    candidate_payloads: list[dict[str, Any]],
    model: str = DEFAULT_DECISION_MODEL,
    timeout_s: float = 15.0,
    base_url: str | None = None,
) -> list[dict[str, Any]]:
    """Rerank candidates using local Liquid D1 (d1:3b) typed decision logprobs.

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

    try:
        from subllm.decisions import decide, resolve_decision_model

        resolved_model = resolve_decision_model(model)
        raw = decide(
            state={"query": query_str, "context": "semcod-search"},
            questions=questions,
            model=resolved_model,
            base_url=base_url,
            timeout_seconds=timeout_s,
            application="semcod-search",
            function="candidate-reranking",
        )
    except Exception as exc:
        logger.debug("Local D1 decision inference failed: %s", exc)
        raise DecisionUnavailableError(f"d1 decision inference failed: {exc}") from exc

    answers = raw.get("answers", {}) if isinstance(raw, dict) else {}
    choice_ans = answers.get("candidate_choice", {}) if isinstance(answers, dict) else {}
    probs = choice_ans.get("probabilities", {}) if isinstance(choice_ans, dict) else {}
    best_id = choice_ans.get("choice")
    conf = float(choice_ans.get("confidence", 0.0))

    rankings: list[dict[str, Any]] = []
    for c in candidate_payloads:
        cid = str(c.get("id") or c.get("project") or c.get("operation_uri") or "")
        prob = float(probs.get(cid, 0.0))
        score = round(max(0.0, min(1.0, prob)), 4)
        is_best = bool(cid and cid == best_id)
        reason = f"d1:3b logprob choice score={score:.4f} (best={is_best}, conf={conf:.3f})"
        rankings.append({
            "id": cid,
            "score": score,
            "reason": reason[:280],
        })

    return rankings
