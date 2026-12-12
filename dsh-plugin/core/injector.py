"""注入：把检索到的 top-k memory 格式化成可注入 prompt 的上下文段。

不全量注入。只注入 active 条目。
"""

from __future__ import annotations

from core.retriever import retrieve
from core.writer import Memory


def inject(
    memories: list[Memory],
    top_k: int = 8,
    types: list[str] | None = None,
    min_importance: float = 0.0,
) -> str:
    """返回格式化的记忆上下文字符串，供注入 prompt。"""
    top = retrieve(memories, top_k=top_k, types=types, min_importance=min_importance)
    if not top:
        return ""
    lines = ["# Relevant Memory", ""]
    for m in top:
        lines.append(f"- [{m.type}] {m.content} (importance={m.importance:.2f})")
    return "\n".join(lines)
