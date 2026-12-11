"""过期/降权：todo 完成后过期；低置信度长期未引用降权。

M3 实现：扫描 active 记忆，按规则更新 status / importance。
"""

from __future__ import annotations

from datetime import datetime, timezone

from core.writer import Memory


def expire_and_decay(
    memories: dict[str, Memory],
    now: str | None = None,
    low_confidence_threshold: float = 0.3,
    decay_importance_delta: float = 0.1,
) -> list[Memory]:
    """扫描记忆，应用过期和降权。返回被修改的 memory 列表。

    规则：
      1. expires_at < now → status = "expired"
      2. confidence < threshold 且 importance > 0 → importance -= delta（不低于 0）
    """
    now_dt = datetime.fromisoformat(now) if now else datetime.now(timezone.utc)
    changed: list[Memory] = []

    for m in memories.values():
        modified = False
        # 过期
        if m.expires_at:
            try:
                exp = datetime.fromisoformat(m.expires_at)
                if exp < now_dt and m.status != "expired":
                    m.status = "expired"
                    m.updated_at = Memory.now_iso()
                    modified = True
            except (ValueError, TypeError):
                pass

        # 降权：低置信度 + active
        if (
            m.status == "active"
            and m.confidence < low_confidence_threshold
            and m.importance > 0.0
        ):
            m.importance = max(0.0, m.importance - decay_importance_delta)
            m.updated_at = Memory.now_iso()
            modified = True

        if modified:
            changed.append(m)
    return changed
