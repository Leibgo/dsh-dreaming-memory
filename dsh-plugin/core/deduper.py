"""去重 + 冲突检测。

去重：同 type + content 语义相似度 > 阈值 → 合并，保留最新来源 + 合并 source_refs。
冲突：同 type + 相似度 > 0.85 且语义方向相反 → 新条目 pending_confirmation，旧条目 superseded。

MVP 语义相似度用简单的 Jaccard / 字符重叠（无 embedding 依赖，离线可跑）。
方向判定简化：同 type + 高相似度即标 pending_confirmation 让人判断，不让模型判方向。
"""

from __future__ import annotations

from dataclasses import dataclass

from core.writer import Memory

DEDUP_SIMILARITY_THRESHOLD = 0.75
CONFLICT_SIMILARITY_THRESHOLD = 0.85


def _tokenize(text: str) -> set[str]:
    return set(text.lower().split())


def _jaccard(a: str, b: str) -> float:
    sa, sb = _tokenize(a), _tokenize(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


@dataclass
class DedupResult:
    """单条新 memory 对已有库的去重/冲突判定。"""

    action: str  # "insert" | "merge" | "conflict"
    target_id: str | None  # merge/conflict 指向的旧 memory id
    merged: Memory | None  # merge 后的 Memory（action=merge 时）


def dedup_one(new: Memory, existing: list[Memory]) -> DedupResult:
    """对单条新 memory，与同 type 的已有条目比较。"""
    candidates = [m for m in existing if m.type == new.type]
    best_sim = 0.0
    best: Memory | None = None
    for m in candidates:
        sim = _jaccard(new.content, m.content)
        if sim > best_sim:
            best_sim = sim
            best = m

    if best is None:
        return DedupResult(action="insert", target_id=None, merged=None)

    if best_sim >= 1.0 - 1e-9:
        # 完全相同 → 合并（幂等），复用旧 id，合并 source_refs
        merged_refs = list(dict.fromkeys(best.source_refs + new.source_refs))
        merged_tags = list(dict.fromkeys(best.tags + new.tags))
        merged = Memory(
            id=best.id,
            type=new.type,
            content=new.content,
            source_refs=merged_refs,
            confidence=max(best.confidence, new.confidence),
            importance=max(best.importance, new.importance),
            status=best.status,  # 保留原状态
            created_at=best.created_at,
            updated_at=new.updated_at,
            expires_at=new.expires_at or best.expires_at,
            conflicts_with=best.conflicts_with,
            tags=merged_tags,
        )
        return DedupResult(action="merge", target_id=best.id, merged=merged)

    if best_sim >= CONFLICT_SIMILARITY_THRESHOLD:
        # 高相似但内容不同 → 标冲突，让人判断方向
        return DedupResult(action="conflict", target_id=best.id, merged=None)

    if best_sim >= DEDUP_SIMILARITY_THRESHOLD:
        # 合并：保留新 content，合并 source_refs，importance 取大
        merged_refs = list(dict.fromkeys(best.source_refs + new.source_refs))
        merged_tags = list(dict.fromkeys(best.tags + new.tags))
        merged = Memory(
            id=best.id,  # 复用旧 id，更新
            type=new.type,
            content=new.content,  # 用最新内容
            source_refs=merged_refs,
            confidence=max(best.confidence, new.confidence),
            importance=max(best.importance, new.importance),
            status="active",
            created_at=best.created_at,
            updated_at=new.updated_at,
            expires_at=new.expires_at or best.expires_at,
            conflicts_with=[],
            tags=merged_tags,
        )
        return DedupResult(action="merge", target_id=best.id, merged=merged)

    return DedupResult(action="insert", target_id=None, merged=None)


def apply_dedup(
    new_memories: list[Memory],
    existing: list[Memory],
) -> tuple[list[Memory], list[tuple[Memory, str, str | None]]]:
    """对新批次统一去重。

    返回 (to_write, conflicts)：
      to_write = 去重后待写入的 memory（insert/merge 结果）
      conflicts = [(new_memory, old_id)] 需标 pending_confirmation
    """
    to_write: list[Memory] = []
    conflicts: list[tuple[Memory, str, str | None]] = []
    # 用 existing 的副本作为滚动参照，避免批次内重复
    rolling = list(existing)

    for new in new_memories:
        r = dedup_one(new, rolling)
        if r.action == "insert":
            to_write.append(new)
            rolling.append(new)
        elif r.action == "merge" and r.merged is not None:
            to_write.append(r.merged)
            # 替换 rolling 中的旧条目
            rolling = [r.merged if m.id == r.merged.id else m for m in rolling]
        elif r.action == "conflict" and r.target_id is not None:
            conflicts.append((new, r.target_id, None))
            # 冲突条目不入 to_write，由 writer 标 pending_confirmation
    return to_write, conflicts
