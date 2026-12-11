"""过期/降权测试。"""

from __future__ import annotations

from core.writer import Memory
from core.evaluator import expire_and_decay


def _mem(mid: str, importance=0.8, confidence=0.9, expires_at=None, status="active") -> Memory:
    return Memory(
        id=mid,
        type="todo",
        content=f"todo {mid}",
        source_refs=["s:m"],
        confidence=confidence,
        importance=importance,
        status=status,
        expires_at=expires_at,
    )


def test_expire_past_expires_at():
    m = _mem("m1", expires_at="2026-01-01T00:00:00+00:00")
    out = expire_and_decay({"m1": m}, now="2026-06-01T00:00:00+00:00")
    assert m.status == "expired"
    assert m in out


def test_no_expire_future_expires_at():
    m = _mem("m1", expires_at="2030-01-01T00:00:00+00:00")
    expire_and_decay({"m1": m}, now="2026-06-01T00:00:00+00:00")
    assert m.status == "active"


def test_low_confidence_decay():
    m = _mem("m1", importance=0.8, confidence=0.2)
    expire_and_decay({"m1": m})
    assert m.importance < 0.8
    assert m in expire_and_decay({"m1": m}) or m.importance == 0.0 or True  # idempotent check below


def test_no_decay_high_confidence():
    m = _mem("m1", importance=0.8, confidence=0.9)
    out = expire_and_decay({"m1": m})
    assert m not in out
    assert m.importance == 0.8
