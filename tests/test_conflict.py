"""冲突标记测试：新旧冲突不静默覆盖，新条目 pending_confirmation，旧条目 superseded。"""

from __future__ import annotations

from core.writer import Memory
from core.deduper import apply_dedup
from core.conflict import mark_conflicts


def _mem(mid: str, content: str, type_: str = "user_preference", source: str = "s1:m1") -> Memory:
    return Memory(
        id=mid,
        type=type_,
        content=content,
        source_refs=[source],
        confidence=0.9,
        importance=0.8,
        status="active",
    )


def test_conflict_marks_both():
    """同 type + 高相似但内容不同 → 新条目 pending_confirmation，旧条目 superseded。"""
    # 长句让 Jaccard 重叠度足够高（只差一个关键词）
    base = "the project must use a specific indentation style for all python source code files in the repository"
    old = _mem("old1", base + " tabs")
    existing = {old.id: old}
    new = _mem("new1", base + " spaces")
    to_write, conflicts = apply_dedup([new], list(existing.values()))

    assert len(conflicts) == 1
    assert conflicts[0][1] == "old1"

    pending = mark_conflicts(conflicts, existing)
    assert len(pending) == 1
    assert pending[0].status == "pending_confirmation"
    assert "old1" in pending[0].conflicts_with
    assert existing["old1"].status == "superseded"
    assert "new1" in existing["old1"].conflicts_with


def test_identical_content_merges_not_conflicts():
    """完全相同内容 → 合并，不标冲突（幂等）。"""
    old = _mem("old1", "use tabs for indentation")
    existing = {old.id: old}
    new = _mem("new1", "use tabs for indentation", source="s1:m2")
    to_write, conflicts = apply_dedup([new], list(existing.values()))
    assert len(conflicts) == 0
    assert len(to_write) == 1
    assert to_write[0].id == "old1"  # 复用旧 id


def test_no_conflict_different_type():
    """不同 type 即使内容相似也不冲突。"""
    old = _mem("old1", "use tabs", type_="user_preference")
    existing = {old.id: old}
    new = _mem("new1", "use tabs", type_="project_convention")
    to_write, conflicts = apply_dedup([new], list(existing.values()))
    assert len(conflicts) == 0
    assert len(to_write) == 1


def test_merge_dedup():
    """同 type + 中等相似（>= 0.75）→ 合并，复用旧 id。"""
    old = _mem("old1", "prefer dark theme editor")
    existing = {old.id: old}
    # 高重叠但非完全相同，且来源不同
    new = _mem("new1", "prefer dark theme editor always", source="s1:m2")
    to_write, conflicts = apply_dedup([new], list(existing.values()))
    assert len(conflicts) == 0
    assert len(to_write) == 1
    assert to_write[0].id == "old1"  # 复用旧 id
    # source_refs 合并去重
    assert set(to_write[0].source_refs) == {"s1:m1", "s1:m2"}


def test_insert_when_dissimilar():
    """低相似 → 直接插入。"""
    old = _mem("old1", "use tabs")
    existing = {old.id: old}
    new = _mem("new1", "deploy to kubernetes cluster")
    to_write, conflicts = apply_dedup([new], list(existing.values()))
    assert len(conflicts) == 0
    assert len(to_write) == 1
    assert to_write[0].id == "new1"
