"""增量读取测试：per-session cursor、重复运行不重复读取。

关键点：cursor 推进，同一 session 第二次 read_new 只返回新增。
"""

from __future__ import annotations

from adapters.protocol import ChatLogAdapter, Message, SessionRef
from core.reader import IncrementalReader


class FakeAdapter(ChatLogAdapter):
    """内存版适配器，按 cursor 过滤。cursor 格式 timestamp|id。"""

    def __init__(self, sessions: dict[str, list[Message]]):
        self.sessions = sessions
        self.cursors: dict[str, str | None] = {sid: None for sid in sessions}

    def list_sessions(self) -> list[SessionRef]:
        return [SessionRef(id=sid) for sid in self.sessions]

    def read_messages(self, session: SessionRef, since_cursor: str | None) -> list[Message]:
        msgs = self.sessions.get(session.id, [])
        if since_cursor is None:
            return list(msgs)
        # cursor = "timestamp|id"，返回 cursor 之后的消息
        cursor_ts, cursor_id = since_cursor.split("|", 1)
        out: list[Message] = []
        for m in msgs:
            if (m.timestamp, m.id) > (cursor_ts, cursor_id):
                out.append(m)
        return out

    def get_cursor(self, session: SessionRef) -> str | None:
        return self.cursors.get(session.id)

    def save_cursor(self, session: SessionRef, cursor: str) -> None:
        self.cursors[session.id] = cursor


def _msg(sid: str, mid: str, ts: str, content: str) -> Message:
    return Message(id=mid, session_id=sid, role="user", content=content, timestamp=ts)


def test_first_read_returns_all():
    adapter = FakeAdapter({"s1": [_msg("s1", "m1", "2026-01-01T00:00:00", "hello")]})
    reader = IncrementalReader(adapter)
    msgs = reader.read_new(SessionRef(id="s1"))
    assert len(msgs) == 1
    assert adapter.get_cursor(SessionRef(id="s1")) is not None


def test_second_read_returns_only_new():
    adapter = FakeAdapter(
        {
            "s1": [
                _msg("s1", "m1", "2026-01-01T00:00:00", "old"),
                _msg("s1", "m2", "2026-01-01T00:01:00", "new"),
            ]
        }
    )
    reader = IncrementalReader(adapter)
    first = reader.read_new(SessionRef(id="s1"))
    assert len(first) == 2
    second = reader.read_new(SessionRef(id="s1"))
    assert len(second) == 0  # 没有新消息

    # 模拟新增一条
    adapter.sessions["s1"].append(_msg("s1", "m3", "2026-01-01T00:02:00", "newer"))
    third = reader.read_new(SessionRef(id="s1"))
    assert len(third) == 1
    assert third[0].id == "m3"


def test_per_session_cursor_isolated():
    adapter = FakeAdapter(
        {
            "s1": [_msg("s1", "m1", "2026-01-01T00:00:00", "a")],
            "s2": [_msg("s2", "m2", "2026-01-01T00:00:00", "b")],
        }
    )
    reader = IncrementalReader(adapter)
    reader.read_new(SessionRef(id="s1"))
    # s2 的 cursor 仍是 None
    assert adapter.get_cursor(SessionRef(id="s1")) is not None
    assert adapter.get_cursor(SessionRef(id="s2")) is None
    reader.read_new(SessionRef(id="s2"))
    assert adapter.get_cursor(SessionRef(id="s2")) is not None


def test_read_all_sessions():
    adapter = FakeAdapter(
        {
            "s1": [_msg("s1", "m1", "2026-01-01T00:00:00", "a")],
            "s2": [_msg("s2", "m2", "2026-01-01T00:00:00", "b")],
        }
    )
    reader = IncrementalReader(adapter)
    out = reader.read_all_sessions()
    assert set(out.keys()) == {"s1", "s2"}
