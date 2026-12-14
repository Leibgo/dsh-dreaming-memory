"""DeepSeek harness 适配器：读取 DSH 本地存储的聊天记录。

会话存储位置：
  ~/.dsh/sessions/<encoded-cwd>/session-<uuid>/session.v4.jsonl.zstd

格式：zstd 压缩的 JSONL，每行一个事件。
  {"type": "session"|"user/message"|"assistant/message"|"tool/call"|"tool/result"|...,
   "seq": <int>, "time": <ms>, "data": {...}}

cursor = 事件 seq（全局递增）。per-session cursor 持久化到 state_dir/cursors.json。

消息提取：
  user/message       → data.content (text array) + data.id
  assistant/message  → data.message.content (text array) + seq
  developer/message  → data.message.content + seq
  tool/call|result   → 作为 tool role
"""

from __future__ import annotations

import json
import os
from pathlib import Path

try:
    import zstandard
    HAS_ZSTD = True
except ImportError:
    HAS_ZSTD = False

from .protocol import ChatLogAdapter, Message, SessionRef


def _encode_cwd(cwd: str) -> str:
    """DSH 把 cwd 的 / 替换成 -- 作为目录名。"""
    return cwd.replace("/", "--")


def _extract_text(content: list | str) -> str:
    """从 content 数组提取 text。content 可能是 str 或 [{type:text,text:...},...]。"""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for block in content:
        if isinstance(block, dict):
            if block.get("type") == "text" and "text" in block:
                parts.append(block["text"])
            elif "text" in block:
                parts.append(str(block["text"]))
        elif isinstance(block, str):
            parts.append(block)
    return "\n".join(parts)


# 事件 type → Message.role 映射
TYPE_TO_ROLE: dict[str, str] = {
    "user/message": "user",
    "assistant/message": "assistant",
    "developer/message": "system",
    "system/message": "system",
    "tool/call": "tool",
    "tool/result": "tool",
}


class DSHSession:
    """一个 DSH session 的定位信息。"""

    def __init__(self, session_id: str, jsonl_path: Path, cwd: str = ""):
        self.session_id = session_id
        self.jsonl_path = jsonl_path
        self.cwd = cwd

    def to_ref(self) -> SessionRef:
        return SessionRef(
            id=self.session_id,
            metadata={
                "path": str(self.jsonl_path),
                "cwd": self.cwd,
            },
        )


class DeepSeekHarnessAdapter(ChatLogAdapter):
    """读取 DeepSeek Harness 本地聊天记录。

    cursor 语义：用事件 seq（int 转 str）。since_cursor="N" 表示只读 seq > N 的事件。
    per-session cursor 持久化到 {state_dir}/cursors.json。
    """

    def __init__(self, dsh_home: str = "~/.dsh", state_dir: str | None = None):
        self.dsh_home = Path(os.path.expanduser(dsh_home))
        self.sessions_root = self.dsh_home / "sessions"
        # cursor 文件放 dsh_home 下或自定义
        self.state_dir = Path(os.path.expanduser(state_dir)) if state_dir else self.dsh_home
        self._cursor_file = self.state_dir / "dreaming-cursors.json"
        self._cursors: dict[str, str] = self._load_cursors()

    def _load_cursors(self) -> dict[str, str]:
        if self._cursor_file.exists():
            with self._cursor_file.open("r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def _save_cursors(self) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        with self._cursor_file.open("w", encoding="utf-8") as f:
            json.dump(self._cursors, f, ensure_ascii=False, indent=2)

    def list_sessions(self) -> list[SessionRef]:
        """遍历 ~/.dsh/sessions/<encoded-cwd>/session-<uuid>/ 找所有 session.v4.jsonl.zstd。

        按 session 创建时间从早到晚排序，保证先整理最早的对话。
        """
        refs: list[SessionRef] = []
        if not self.sessions_root.exists():
            return refs
        for cwd_dir in self.sessions_root.iterdir():
            if not cwd_dir.is_dir():
                continue
            # 目录名格式：--Users-loubei-...  开头的 -- 表示绝对路径根 /
            name = cwd_dir.name
            if name.startswith("--"):
                cwd = "/" + name[2:].replace("--", "/")
            else:
                cwd = name.replace("--", "/")
            for session_dir in cwd_dir.iterdir():
                if not session_dir.is_dir() or not session_dir.name.startswith("session-"):
                    continue
                jsonl = session_dir / "session.v4.jsonl.zstd"
                if jsonl.exists():
                    sid = session_dir.name  # session-<uuid>
                    created_at = self._read_session_created_at(jsonl)
                    if created_at is None:
                        # 读不到 createdAt 时退回文件修改时间
                        created_at = int(jsonl.stat().st_mtime * 1000)
                    refs.append(
                        SessionRef(
                            id=sid,
                            metadata={
                                "path": str(jsonl),
                                "cwd": cwd,
                                "created_at": created_at,
                            },
                        )
                    )
        refs.sort(key=lambda r: (r.metadata.get("created_at") or 0, r.id))
        return refs

    @staticmethod
    def _read_session_created_at(jsonl: Path) -> int | None:
        """从 session 文件首行读 createdAt（毫秒时间戳）。"""
        if not HAS_ZSTD:
            return None
        try:
            dctx = zstandard.ZstdDecompressor()
            with jsonl.open("rb") as fh:
                with dctx.stream_reader(fh) as reader:
                    raw = reader.read(4096)
            first_line = raw.decode("utf-8", errors="ignore").splitlines()[0]
            event = json.loads(first_line)
            created_at = event.get("createdAt")
            if isinstance(created_at, (int, float)):
                return int(created_at)
        except (OSError, ValueError, json.JSONDecodeError, IndexError):
            pass
        return None

    def _read_events(self, jsonl_path: Path) -> list[dict]:
        """读 zstd 压缩的 JSONL，返回事件列表。"""
        if not HAS_ZSTD:
            raise RuntimeError("需要 zstandard 库：pip install zstandard")
        dctx = zstandard.ZstdDecompressor()
        with jsonl_path.open("rb") as fh:
            with dctx.stream_reader(fh) as reader:
                text = reader.read().decode("utf-8")
        events: list[dict] = []
        for ln in text.splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                events.append(json.loads(ln))
            except json.JSONDecodeError:
                continue
        return events

    def read_messages(
        self,
        session: SessionRef,
        since_cursor: str | None,
    ) -> list[Message]:
        """读取 session 中 cursor 之后的消息事件，按 seq 升序。"""
        jsonl_path = Path(session.metadata.get("path", ""))
        if not jsonl_path.exists():
            return []
        events = self._read_events(jsonl_path)

        cursor_seq = int(since_cursor) if since_cursor else -1
        messages: list[Message] = []
        for ev in events:
            etype = ev.get("type", "")
            seq = ev.get("seq", 0)
            if seq <= cursor_seq:
                continue
            role = TYPE_TO_ROLE.get(etype)
            if role is None:
                continue  # 跳过非消息事件
            data = ev.get("data", {})
            # 提取 content 和 id
            if etype in ("user/message", "agent/inbox/spliced"):
                content = _extract_text(data.get("content", []))
                msg_id = data.get("id", str(seq))
            elif etype in ("assistant/message", "developer/message", "system/message"):
                msg = data.get("message", {})
                content = _extract_text(msg.get("content", []))
                msg_id = str(seq)
            elif etype == "tool/call":
                content = f"[tool/call] {data.get('name','')}: {data.get('arguments','')}"
                msg_id = str(seq)
            elif etype == "tool/result":
                content = _extract_text(data.get("message", {}).get("content", []))
                msg_id = str(seq)
            else:
                continue

            if not content.strip():
                continue

            # time 是 ms epoch → ISO8601
            ts_ms = ev.get("time", 0)
            from datetime import datetime, timezone
            ts = (
                datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).isoformat()
                if ts_ms
                else ""
            )

            messages.append(
                Message(
                    id=msg_id,
                    session_id=session.id,
                    role=role,
                    content=content,
                    timestamp=ts,
                    metadata={"seq": seq, "type": etype},
                )
            )
        return messages

    def get_cursor(self, session: SessionRef) -> str | None:
        return self._cursors.get(session.id)

    def save_cursor(self, session: SessionRef, cursor: str) -> None:
        self._cursors[session.id] = cursor
        self._save_cursors()
