"""增量读取：用 per-session cursor 只读新消息。

reader 持有适配器引用，逐 session 读 cursor 之后的消息，读完后推进 cursor。
cursor 用事件 seq（DSH）或 timestamp|id（通用）。
"""

from __future__ import annotations

from adapters.protocol import ChatLogAdapter, Message, SessionRef


class IncrementalReader:
    """按 session 增量读取，自动推进 per-session cursor。"""

    def __init__(self, adapter: ChatLogAdapter):
        self.adapter = adapter

    def read_new(self, session: SessionRef) -> list[Message]:
        """读该 session 的 cursor 之后新消息，读完后 save_cursor 推进。

        cursor 推进策略：用最后一条消息的 metadata.seq（如果有）或 timestamp|id。
        """
        cursor = self.adapter.get_cursor(session)
        messages = self.adapter.read_messages(session, cursor)
        if messages:
            last = messages[-1]
            # 优先用 seq（DSH 适配器），否则用 timestamp|id
            if last.metadata and "seq" in last.metadata:
                new_cursor = str(last.metadata["seq"])
            else:
                new_cursor = f"{last.timestamp}|{last.id}"
            self.adapter.save_cursor(session, new_cursor)
        return messages

    def read_all_sessions(self) -> dict[str, list[Message]]:
        """遍历所有 session，返回 {session_id: [new_messages]}。"""
        out: dict[str, list[Message]] = {}
        for s in self.adapter.list_sessions():
            msgs = self.read_new(s)
            if msgs:
                out[s.id] = msgs
        return out
