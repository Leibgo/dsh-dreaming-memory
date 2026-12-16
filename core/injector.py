"""注入：把检索到的 top-k memory 格式化成可注入 prompt 的上下文段。

不全量注入。只注入 active 条目。支持 hybrid query 召回。
"""

from __future__ import annotations

from core.retriever import retrieve_scored
from core.writer import Memory


def inject(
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
    show_scores: bool | None = None,
) -> str:
    """返回格式化的记忆上下文字符串，供注入 prompt。"""
    cfg = dict(retrieve_cfg or {})
    if show_scores is None:
        show_scores = bool(cfg.get("show_scores", True))

    scored = retrieve_scored(
        memories,
        top_k=top_k,
        types=types,
        min_importance=min_importance,
        query=query,
        vector_index=vector_index,
        bm25_index=bm25_index,
        embedder=embedder,
        retrieve_cfg=cfg,
    )
    if not scored:
        return ""
    lines = ["# Relevant Memory", ""]
    for m, score in scored:
        if show_scores:
            lines.append(
                f"- [{m.type}] {m.content} "
                f"(importance={m.importance:.2f}, score={score:.2f})"
            )
        else:
            lines.append(
                f"- [{m.type}] {m.content} (importance={m.importance:.2f})"
            )
    return "\n".join(lines)
