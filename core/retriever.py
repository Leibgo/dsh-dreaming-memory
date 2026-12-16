"""检索：hybrid（向量 + BM25 + 重排）或 importance top-k 回退。

无 query / mode=importance / 无可用通道时，回退到 importance + type 过滤 top-k。
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from core.writer import Memory

log = logging.getLogger(__name__)

_DEFAULT_WEIGHTS = {
    "semantic": 0.45,
    "bm25": 0.25,
    "importance": 0.20,
    "recency": 0.10,
}


def retrieve(
    memories: list[Memory],
    top_k: int = 8,
    types: list[str] | None = None,
    min_importance: float = 0.0,
    query: str | None = None,
    *,
    vector_index=None,
    bm25_index=None,
    embedder=None,
    retrieve_cfg: dict | None = None,
) -> list[Memory]:
    """检索 top-k active 记忆。返回 Memory 列表（兼容旧调用）。"""
    scored = retrieve_scored(
        memories,
        top_k=top_k,
        types=types,
        min_importance=min_importance,
        query=query,
        vector_index=vector_index,
        bm25_index=bm25_index,
        embedder=embedder,
        retrieve_cfg=retrieve_cfg,
    )
    return [m for m, _ in scored]


def retrieve_scored(
    memories: list[Memory],
    top_k: int = 8,
    types: list[str] | None = None,
    min_importance: float = 0.0,
    query: str | None = None,
    *,
    vector_index=None,
    bm25_index=None,
    embedder=None,
    retrieve_cfg: dict | None = None,
) -> list[tuple[Memory, float]]:
    """检索并返回 (Memory, score) 列表。"""
    cfg = retrieve_cfg or {}
    mode = cfg.get("mode", "hybrid")
    candidates = _filter_candidates(memories, types, min_importance)
    if not candidates:
        return []

    use_hybrid = (
        mode == "hybrid"
        and bool(query and query.strip())
    )
    if not use_hybrid:
        return _importance_top_k(candidates, top_k)

    try:
        return _hybrid_retrieve(
            candidates,
            query=query.strip(),
            top_k=top_k,
            vector_index=vector_index,
            bm25_index=bm25_index,
            embedder=embedder,
            cfg=cfg,
        )
    except Exception as e:
        log.warning("hybrid retrieve failed, fallback to importance: %s", e)
        return _importance_top_k(candidates, top_k)


def _filter_candidates(
    memories: list[Memory],
    types: list[str] | None,
    min_importance: float,
) -> list[Memory]:
    candidates = [m for m in memories if m.status == "active"]
    if types is not None:
        candidates = [m for m in candidates if m.type in types]
    return [m for m in candidates if m.importance >= min_importance]


def _importance_top_k(
    candidates: list[Memory], top_k: int
) -> list[tuple[Memory, float]]:
    ranked = sorted(candidates, key=lambda m: -m.importance)
    return [(m, float(m.importance)) for m in ranked[:top_k]]


def _hybrid_retrieve(
    candidates: list[Memory],
    query: str,
    top_k: int,
    vector_index,
    bm25_index,
    embedder,
    cfg: dict,
) -> list[tuple[Memory, float]]:
    by_id = {m.id: m for m in candidates}
    allowed = set(by_id.keys())
    vector_top_n = int(cfg.get("vector_top_n", 20))
    bm25_top_n = int(cfg.get("bm25_top_n", 20))
    half_life = float(cfg.get("half_life_days", 30))
    weights = {**_DEFAULT_WEIGHTS, **(cfg.get("weights") or {})}

    sem_scores: dict[str, float] = {}
    bm25_scores: dict[str, float] = {}

    # 语义通道
    if embedder is not None and vector_index is not None and getattr(vector_index, "size", 0) > 0:
        try:
            qvec = embedder.embed_query(query)
            for mid, s in vector_index.search(qvec, top_n=vector_top_n, allowed_ids=allowed):
                sem_scores[mid] = s
        except Exception as e:
            log.warning("semantic channel unavailable: %s", e)

    # BM25 通道
    if bm25_index is not None and getattr(bm25_index, "n_docs", 0) > 0:
        try:
            for mid, s in bm25_index.search(query, top_n=bm25_top_n, allowed_ids=allowed):
                bm25_scores[mid] = s
        except Exception as e:
            log.warning("BM25 channel unavailable: %s", e)

    # 无召回通道：回退 importance
    if not sem_scores and not bm25_scores:
        log.info("no retrieval channels available, fallback to importance")
        return _importance_top_k(candidates, top_k)

    candidate_ids = set(sem_scores) | set(bm25_scores)
    # 保证 importance/recency 也能参与：若召回过少，用 importance 补齐候选
    if len(candidate_ids) < top_k:
        for m in sorted(candidates, key=lambda x: -x.importance):
            candidate_ids.add(m.id)
            if len(candidate_ids) >= max(top_k, vector_top_n):
                break

    sem_norm = _minmax(sem_scores)
    bm25_norm = _minmax(bm25_scores)

    # 缺通道时权重归一到其余通道
    active_weights = dict(weights)
    if not sem_scores:
        active_weights["semantic"] = 0.0
    if not bm25_scores:
        active_weights["bm25"] = 0.0
    active_weights = _normalize_weights(active_weights)

    now = datetime.now().astimezone()
    scored: list[tuple[Memory, float]] = []
    for mid in candidate_ids:
        m = by_id.get(mid)
        if m is None:
            continue
        rec = _recency(m.updated_at or m.created_at, now, half_life)
        score = (
            active_weights["semantic"] * sem_norm.get(mid, 0.0)
            + active_weights["bm25"] * bm25_norm.get(mid, 0.0)
            + active_weights["importance"] * float(m.importance)
            + active_weights["recency"] * rec
        )
        scored.append((m, score))

    scored.sort(key=lambda x: -x[1])
    return scored[:top_k]


def _minmax(scores: dict[str, float]) -> dict[str, float]:
    if not scores:
        return {}
    vals = list(scores.values())
    lo, hi = min(vals), max(vals)
    if hi - lo < 1e-12:
        return {k: 1.0 for k in scores}
    return {k: (v - lo) / (hi - lo) for k, v in scores.items()}


def _normalize_weights(weights: dict[str, float]) -> dict[str, float]:
    keys = ("semantic", "bm25", "importance", "recency")
    w = {k: max(0.0, float(weights.get(k, 0.0))) for k in keys}
    total = sum(w.values())
    if total <= 0:
        return {k: 0.25 for k in keys}
    return {k: v / total for k, v in w.items()}


def _recency(ts: str, now: datetime, half_life_days: float) -> float:
    """指数衰减近因分：updated_at 越近越接近 1。"""
    if not ts or half_life_days <= 0:
        return 0.5
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=now.tzinfo or timezone.utc)
        age_days = max(0.0, (now - dt).total_seconds() / 86400.0)
        return math.exp(-math.log(2) * age_days / half_life_days)
    except Exception:
        return 0.5
