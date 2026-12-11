"""冲突标记：把冲突条目标 pending_confirmation，旧条目标 superseded。

不静默覆盖。冲突判定在 deduper 里完成，这里只做状态标记。
"""

from __future__ import annotations

from core.writer import Memory


def mark_conflicts(
    conflicts: list[tuple[Memory, str, str | None]],
    existing: dict[str, Memory],
) -> list[Memory]:
    """对冲突列表打标。

    conflicts: [(new_memory, old_id, _)] from deduper.apply_dedup
    existing: 当前 index.json 的 {id: Memory}

    返回待写入的新条目（pending_confirmation 状态），
    并就地修改 existing 中被 supersede 的旧条目。
    """
    to_write: list[Memory] = []
    for new, old_id, _ in conflicts:
        old = existing.get(old_id)
        if old is not None:
            old.status = "superseded"
            old.updated_at = Memory.now_iso()
            old.conflicts_with = list(dict.fromkeys(old.conflicts_with + [new.id]))

        new.status = "pending_confirmation"
        new.conflicts_with = list(dict.fromkeys(new.conflicts_with + [old_id]))
        new.updated_at = Memory.now_iso()
        to_write.append(new)
    return to_write
