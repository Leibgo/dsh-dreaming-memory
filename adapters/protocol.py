"""适配器协议：所有 harness 适配器实现此接口。

per-session cursor：每个 session 独立游标，适配器按 session 存取进度。
第一版只有 deepseek_harness 适配器，接口可扩展到其他 harness。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class SessionRef:
    """一个聊天 session 的引用，跨适配器稳定。"""

    id: str
    # 适配器内部用，比如文件路径、数据库名等
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Message:
    """单条消息，适配器输出。"""

    id: str
    session_id: str
    role: str  # user | assistant | tool | system
    content: str
    timestamp: str  # ISO8601
    metadata: dict[str, Any] = field(default_factory=dict)


class ChatLogAdapter(Protocol):
    """适配器协议：读取某 harness 的聊天记录。

    cursor 语义：per-session，适配器自行持久化（文件/sqlite 均可），
    返回值是"下次读取的起点"，通常是最后一条消息的 id 或 timestamp。
    """

    def list_sessions(self) -> list[SessionRef]:
        """列出所有可读 session。"""
        ...

    def read_messages(
        self,
        session: SessionRef,
        since_cursor: str | None,
    ) -> list[Message]:
        """读取 session 中 cursor 之后的新消息，不含 cursor 本身。

        since_cursor=None 表示从头读。返回按时间升序。
        """
        ...

    def get_cursor(self, session: SessionRef) -> str | None:
        """读取该 session 的游标。None 表示未读过。"""
        ...

    def save_cursor(self, session: SessionRef, cursor: str) -> None:
        """持久化该 session 的游标。"""
        ...
