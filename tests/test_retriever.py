"""检索 top-k 测试：importance 降序 + type 过滤 + 只返回 active。"""

from __future__ import annotations

from core.retriever import retrieve
from core.injector import inject
from core.writer import Memory


def _mem(mid: str, importance: float, type_: str = "fact", status: str = "active") -> Memory:
    return Memory(
        id=mid,
        type=type_,
        content=f"content-{mid}",
        source_refs=["s:m"],
        confidence=0.8,
        importance=importance,
        status=status,
    )


def test_top_k_limit():
    mems = [_mem(f"m{i}", 0.1 * i) for i in range(1, 11)]
    out = retrieve(mems, top_k=3)
    assert len(out) == 3
    # importance 降序
    assert out[0].importance >= out[1].importance >= out[2].importance
    assert out[0].id == "m10"  # importance=0.9 最高


def test_type_filter():
    mems = [
        _mem("m1", 0.9, "user_preference"),
        _mem("m2", 0.8, "fact"),
        _mem("m3", 0.7, "project_convention"),
    ]
    out = retrieve(mems, top_k=8, types=["user_preference", "project_convention"])
    assert len(out) == 2
    assert {m.id for m in out} == {"m1", "m3"}


def test_only_active():
    mems = [
        _mem("m1", 0.9, status="active"),
        _mem("m2", 0.9, status="pending_confirmation"),
        _mem("m3", 0.9, status="expired"),
        _mem("m4", 0.9, status="superseded"),
    ]
    out = retrieve(mems, top_k=8)
    assert len(out) == 1
    assert out[0].id == "m1"


def test_min_importance_filter():
    mems = [_mem(f"m{i}", 0.1 * i) for i in range(1, 6)]
    out = retrieve(mems, top_k=10, min_importance=0.3)
    assert all(m.importance >= 0.3 for m in out)


def test_inject_returns_string():
    mems = [_mem("m1", 0.9, "user_preference")]
    s = inject(mems, top_k=8, types=["user_preference"])
    assert isinstance(s, str)
    assert "content-m1" in s


def test_inject_empty_returns_empty():
    s = inject([], top_k=8)
    assert s == ""
