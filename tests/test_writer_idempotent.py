"""writer 幂等测试：重复写入相同 id 不产生重复条目；index.json 是真相源。"""

from __future__ import annotations

import json

from core.writer import Memory, MemoryWriter


def _mem(mid: str, content: str = "test") -> Memory:
    return Memory(
        id=mid,
        type="fact",
        content=content,
        source_refs=["s1:m1"],
        confidence=0.8,
        importance=0.5,
    )


def test_now_iso_uses_local_timezone():
    """写入的时间戳使用本地时区偏移。"""
    from datetime import datetime

    t = datetime.fromisoformat(Memory.now_iso())
    assert t.utcoffset() == datetime.now().astimezone().utcoffset()


def test_write_idempotent_same_id(tmp_path):
    """相同 id 重复写入，index.json 中只有一条。"""
    writer = MemoryWriter(str(tmp_path))
    m = _mem("m1", "hello")
    writer.write([m])
    writer.write([m])  # 重复
    writer.write([m])  # 再重复

    with (tmp_path / "index.json").open() as f:
        arr = json.load(f)
    assert len(arr) == 1
    assert arr[0]["id"] == "m1"


def test_write_updates_existing(tmp_path):
    """同 id 不同 content → 更新，不新增。"""
    writer = MemoryWriter(str(tmp_path))
    writer.write([_mem("m1", "old content")])
    writer.write([_mem("m1", "new content")])

    loaded = writer.load_index()
    assert len(loaded) == 1
    assert loaded["m1"].content == "new content"


def test_rejects_secret_output(tmp_path):
    """输出层兜底：content 含密钥 → 拒写。"""
    writer = MemoryWriter(str(tmp_path))
    bad = Memory(
        id="bad1",
        type="fact",
        content="token is sk-1234567890abcdef",
        source_refs=["s1:m1"],
        confidence=0.8,
        importance=0.5,
    )
    accepted, rejected = writer.write([bad])
    assert accepted == 0
    assert rejected == 1
    loaded = writer.load_index()
    assert "bad1" not in loaded


def test_memory_md_is_derived_view(tmp_path):
    """memory.md 从 index.json 渲染，写入后存在且含内容。"""
    writer = MemoryWriter(str(tmp_path))
    writer.write([_mem("m1", "hello world")])
    md = (tmp_path / "memory.md").read_text(encoding="utf-8")
    assert "hello world" in md
    assert "Derived" in md or "派生" in md


def test_render_markdown_rebuilds_from_index(tmp_path):
    """删 memory.md 后 render 能从 index.json 重建。"""
    writer = MemoryWriter(str(tmp_path))
    writer.write([_mem("m1", "content here")])
    (tmp_path / "memory.md").unlink()
    assert not (tmp_path / "memory.md").exists()
    writer.render_markdown()
    assert (tmp_path / "memory.md").exists()
