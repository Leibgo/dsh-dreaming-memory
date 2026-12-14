"""Pipeline 端到端测试：reader→redactor→extractor→deduper→conflict→writer。

用 FakeAdapter + MockLLMClient 验证完整流程。
"""

from __future__ import annotations

import json

from adapters.protocol import ChatLogAdapter, Message, SessionRef
from core.extractor import Extractor, MockLLMClient
from core.pipeline import DreamingPipeline
from core.writer import MemoryWriter


class FakeAdapter(ChatLogAdapter):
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


def test_pipeline_empty_no_messages(tmp_path):
    adapter = FakeAdapter({"s1": []})
    ext = Extractor(MockLLMClient("[]"))
    writer = MemoryWriter(str(tmp_path))
    pipe = DreamingPipeline(adapter, ext, writer)
    result = pipe.run()
    assert result.messages_read == 0
    assert result.accepted == 0


def test_pipeline_extracts_and_writes(tmp_path):
    msgs = [
        _msg("s1", "m1", 1, "user", "我喜欢用 tabs 缩进，项目用 Python 3.11"),
    ]
    adapter = FakeAdapter({"s1": msgs})
    response = '''[
      {"type": "user_preference", "content": "用户喜欢用 tabs 缩进", "confidence": 0.9, "tags": ["editor"]},
      {"type": "fact", "content": "项目用 Python 3.11", "confidence": 0.8}
    ]'''
    ext = Extractor(MockLLMClient(response))
    writer = MemoryWriter(str(tmp_path))
    pipe = DreamingPipeline(adapter, ext, writer)
    result = pipe.run()

    assert result.sessions_read == 1
    assert result.messages_read == 1
    assert result.items_extracted == 2
    assert result.accepted == 2
    assert result.rejected_redaction == 0

    # index.json 写入
    with (tmp_path / "index.json").open() as f:
        arr = json.load(f)
    assert len(arr) == 2

    # memory.md 渲染
    assert (tmp_path / "memory.md").exists()
    md = (tmp_path / "memory.md").read_text()
    assert "tabs" in md
    assert "Python 3.11" in md


def test_pipeline_rejects_secret_in_output(tmp_path):
    """输出层兜底：模型返回的 content 含密钥 → 拒写。"""
    msgs = [_msg("s1", "m1", 1, "user", "我的 key 是 sk-1234567890abcdef")]
    adapter = FakeAdapter({"s1": msgs})
    response = '''[{"type": "fact", "content": "key 是 sk-1234567890abcdef", "confidence": 0.8}]'''
    ext = Extractor(MockLLMClient(response))
    writer = MemoryWriter(str(tmp_path))
    pipe = DreamingPipeline(adapter, ext, writer)
    result = pipe.run()

    assert result.accepted == 0
    assert result.rejected_redaction == 1
    # index.json 不含密钥
    with (tmp_path / "index.json").open() as f:
        arr = json.load(f)
    assert len(arr) == 0


def test_pipeline_incremental_idempotent(tmp_path):
    """第二次 run 没有新消息，不重复写入。"""
    msgs = [_msg("s1", "m1", 1, "user", "项目用 Python 3.11")]
    adapter = FakeAdapter({"s1": msgs})
    response = '[{"type": "fact", "content": "项目用 Python 3.11", "confidence": 0.8}]'
    ext = Extractor(MockLLMClient(response))
    writer = MemoryWriter(str(tmp_path))
    pipe = DreamingPipeline(adapter, ext, writer)

    r1 = pipe.run()
    assert r1.accepted == 1
    r2 = pipe.run()
    assert r2.messages_read == 0
    assert r2.accepted == 0


def test_pipeline_redacts_input(tmp_path):
    """输入层脱敏：喂给 extractor 的 content 不含原始密钥。

    用 MockLLMClient 记录收到的 prompt，验证密钥被替换。
    """
    from core.llm_client import LLMResponse

    msgs = [_msg("s1", "m1", 1, "user", "密码 password=hunter2please 很重要")]
    adapter = FakeAdapter({"s1": msgs})

    class PromptCapture(MockLLMClient):
        def __init__(self):
            super().__init__("[]")
            self.received_prompt = ""

        def complete(self, prompt: str) -> LLMResponse:
            self.received_prompt = prompt
            return LLMResponse(text="[]", usage={})

    capture = PromptCapture()
    ext = Extractor(capture)
    writer = MemoryWriter(str(tmp_path))
    pipe = DreamingPipeline(adapter, ext, writer)
    pipe.run()

    # 喂给模型的 prompt 里不含原始密码
    assert "hunter2please" not in capture.received_prompt
    assert "[REDACTED:password]" in capture.received_prompt


def test_pipeline_dedup_merges_duplicate(tmp_path):
    """两个 session 抽出相同内容 → 去重合并为一条。"""
    msgs1 = [_msg("s1", "m1", 1, "user", "用户喜欢用 tabs 缩进")]
    msgs2 = [_msg("s2", "m2", 1, "user", "用户喜欢用 tabs 缩进")]
    adapter = FakeAdapter({"s1": msgs1, "s2": msgs2})
    response = '[{"type": "user_preference", "content": "用户喜欢用 tabs 缩进", "confidence": 0.9}]'
    ext = Extractor(MockLLMClient(response))
    writer = MemoryWriter(str(tmp_path))
    pipe = DreamingPipeline(adapter, ext, writer)

    result = pipe.run()
    # 两批各抽 1 条，但去重后合并
    with (tmp_path / "index.json").open() as f:
        arr = json.load(f)
    # 去重后应该只有 1 条（stable id 相同）
    assert len(arr) == 1
