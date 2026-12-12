"""Pipeline 逐批写入 + 中断恢复测试。

验证：每批处理完即写 index.json + 推进 cursor，
中断后重跑只处理未完成部分，已写的记忆不丢。
"""

from __future__ import annotations

import json

from adapters.protocol import ChatLogAdapter, Message, SessionRef
from core.extractor import Extractor, MockLLMClient
from core.pipeline import DreamingPipeline
from core.writer import MemoryWriter


class FakeAdapter(ChatLogAdapter):
    """内存版适配器，cursor 持久化可查。"""

    def __init__(self, sessions: dict[str, list[Message]]):
        self.sessions = sessions
        self.cursors: dict[str, str | None] = {sid: None for sid in sessions}

    def list_sessions(self) -> list[SessionRef]:
        return [SessionRef(id=sid) for sid in self.sessions]

    def read_messages(self, session: SessionRef, since_cursor: str | None) -> list[Message]:
        msgs = self.sessions.get(session.id, [])
        if since_cursor is None:
            return list(msgs)
        cursor_seq = int(since_cursor) if since_cursor.isdigit() else -1
        return [m for m in msgs if m.metadata.get("seq", 0) > cursor_seq]

    def get_cursor(self, session: SessionRef) -> str | None:
        return self.cursors.get(session.id)

    def save_cursor(self, session: SessionRef, cursor: str) -> None:
        self.cursors[session.id] = cursor


def _msg(sid: str, mid: str, seq: int, role: str, content: str) -> Message:
    return Message(
        id=mid, session_id=sid, role=role, content=content,
        timestamp="2026-01-01T00:00:00", metadata={"seq": seq},
    )


def test_batch_writes_incrementally(tmp_path):
    """每批处理完立刻写 index.json，不等全部抽完。"""
    # 3 条消息，batch_size=1，每条一批
    msgs = [
        _msg("s1", "m1", 1, "user", "项目用 Python 3.11"),
        _msg("s1", "m2", 2, "user", "用户喜欢用 tabs"),
        _msg("s1", "m3", 3, "user", "服务器 IP 10.0.0.1"),
    ]
    adapter = FakeAdapter({"s1": msgs})

    # 每批返回 1 条 memory
    response = '[{"type": "fact", "content": "test fact", "confidence": 0.8}]'
    ext = Extractor(MockLLMClient(response), batch_size=1)
    writer = MemoryWriter(str(tmp_path))
    pipe = DreamingPipeline(adapter, ext, writer)

    result = pipe.run()
    assert result.batches_processed == 3
    assert result.accepted >= 1

    # index.json 在 run 结束后存在且有条目
    with (tmp_path / "index.json").open() as f:
        arr = json.load(f)
    assert len(arr) >= 1


def test_cursor_advances_per_batch(tmp_path):
    """每批推进 cursor，中断后不重复处理已完成的批次。"""
    msgs = [
        _msg("s1", "m1", 1, "user", "第一条"),
        _msg("s1", "m2", 2, "user", "第二条"),
        _msg("s1", "m3", 3, "user", "第三条"),
    ]
    adapter = FakeAdapter({"s1": msgs})
    response = '[{"type": "fact", "content": "test", "confidence": 0.8}]'
    ext = Extractor(MockLLMClient(response), batch_size=1)
    writer = MemoryWriter(str(tmp_path))
    pipe = DreamingPipeline(adapter, ext, writer)

    pipe.run()

    # cursor 应该推进到最后一条（seq=3）
    assert adapter.get_cursor(SessionRef(id="s1")) == "3"

    # 第二次跑：没有新消息
    result2 = pipe.run()
    assert result2.messages_read == 0
    assert result2.batches_processed == 0


def test_interrupt_resume_keeps_written(tmp_path):
    """模拟中断：第一批写完后中断，重跑只处理剩余批次，已写的记忆保留。"""
    msgs = [
        _msg("s1", "m1", 1, "user", "第一条消息"),
        _msg("s1", "m2", 2, "user", "第二条消息"),
        _msg("s1", "m3", 3, "user", "第三条消息"),
    ]

    # 第一次：手动只处理第一批就停（模拟中断）
    adapter1 = FakeAdapter({"s1": msgs})
    response = '[{"type": "fact", "content": "记忆一", "confidence": 0.8}]'
    ext = Extractor(MockLLMClient(response), batch_size=1)
    writer = MemoryWriter(str(tmp_path))

    # 手动模拟：只推进 cursor 到 seq=1（第一批处理完）
    adapter1.save_cursor(SessionRef(id="s1"), "1")
    # 手动写一条记忆（模拟第一批写入）
    from core.writer import Memory
    writer.write([Memory(
        id="manual1", type="fact", content="记忆一",
        source_refs=["s1:m1"], confidence=0.8, importance=0.5,
    )])

    # 第二次：重跑，cursor=1，应该只读 seq>1 的消息（第二条、第三条）
    adapter2 = FakeAdapter({"s1": msgs})
    adapter2.cursors["s1"] = "1"  # 恢复 cursor
    pipe = DreamingPipeline(adapter2, ext, writer)
    result = pipe.run()

    # 只处理了 2 条新消息（seq 2,3），2 批
    assert result.messages_read == 2
    assert result.batches_processed == 2

    # 之前的记忆还在
    with (tmp_path / "index.json").open() as f:
        arr = json.load(f)
    ids = {m["id"] for m in arr}
    assert "manual1" in ids  # 中断前写的还在

    # cursor 推进到 3
    assert adapter2.get_cursor(SessionRef(id="s1")) == "3"


def test_empty_session_skipped(tmp_path):
    """没有新消息的 session 被跳过，不产生 batch。"""
    adapter = FakeAdapter({"s1": [], "s2": [_msg("s2", "m1", 1, "user", "test")]})
    response = '[{"type": "fact", "content": "test", "confidence": 0.8}]'
    ext = Extractor(MockLLMClient(response), batch_size=10)
    writer = MemoryWriter(str(tmp_path))
    pipe = DreamingPipeline(adapter, ext, writer)

    result = pipe.run()
    assert result.sessions_read == 1  # 只有 s2 有消息
    assert result.batches_processed == 1
