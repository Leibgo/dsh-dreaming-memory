"""检索：importance + type 过滤取 top-k。

MVP 不做语义检索（无 embedding 依赖），按 importance 降序 + type 过滤。
后续 M4+ 可加 embedding 做语义检索。
"""

from __future__ import annotations

from core.writer import Memory


def retrieve(
    memories: list[Memory],
    top_k: int = 8,
    types: list[str] | None = None,
    min_importance: float = 0.0,
) -> list[Memory]:
    """检索 top-k active 记忆。

    过滤条件：
      - status == "active"
      - type 在 types 列表里（types=None 表示不过滤）
      - importance >= min_importance
    排序：importance 降序，取 top_k。
    """
    candidates = [m for m in memories if m.status == "active"]
    if types is not None:
        candidates = [m for m in candidates if m.type in types]
    candidates = [m for m in candidates if m.importance >= min_importance]
    candidates.sort(key=lambda m: -m.importance)
    return candidates[:top_k]
