"""DSH 适配器集成测试：用真实的 ~/.dsh/sessions 数据验证。

如果 DSH 不存在则 skip。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from adapters.deepseek_harness import DeepSeekHarnessAdapter
from adapters.protocol import SessionRef
from core.reader import IncrementalReader

DSH_HOME = os.path.expanduser("~/.dsh")


@pytest.fixture
def adapter(tmp_path):
    if not Path(DSH_HOME, "sessions").exists():
        pytest.skip("DSH sessions dir not found")
    return DeepSeekHarnessAdapter(dsh_home=DSH_HOME, state_dir=str(tmp_path))


def test_list_sessions_returns_real(adapter):
    sessions = adapter.list_sessions()
    assert len(sessions) > 0
    for s in sessions:
        assert s.id.startswith("session-")
        assert "path" in s.metadata
        assert Path(s.metadata["path"]).exists()


def test_read_messages_returns_content(adapter):
    sessions = adapter.list_sessions()
    # 找一个有内容的 session
    messages = []
    for s in sessions:
        msgs = adapter.read_messages(s, None)
        if msgs:
            messages = msgs
            break
    assert len(messages) > 0
    # 至少有一条 user 或 assistant
    roles = {m.role for m in messages}
    assert roles & {"user", "assistant"}
    # 每条都有 content
    for m in messages:
        assert m.content
        assert m.session_id


def test_incremental_cursor_seq(adapter):
    """per-session cursor 用 seq，第二次读不返回已读。"""
    sessions = adapter.list_sessions()
    # 找消息最多的 session
    best = None
    best_n = 0
    for s in sessions:
        msgs = adapter.read_messages(s, None)
        if len(msgs) > best_n:
            best_n = len(msgs)
            best = s
    if best is None or best_n < 2:
        pytest.skip("no session with >=2 messages")

    reader = IncrementalReader(adapter)
    first = reader.read_new(best)
    assert len(first) > 0
    cursor = adapter.get_cursor(best)
    assert cursor is not None
    # 第二次读应该返回空（cursor 已推进到最后）
    second = reader.read_new(best)
    assert len(second) == 0


def test_cursor_isolated_per_session(adapter):
    sessions = adapter.list_sessions()
    if len(sessions) < 2:
        pytest.skip("need >=2 sessions")
    reader = IncrementalReader(reader_adapter=adapter) if False else IncrementalReader(adapter)
    # 读第一个
    reader.read_new(sessions[0])
    assert adapter.get_cursor(sessions[0]) is not None
    # 第二个 cursor 仍是 None
    assert adapter.get_cursor(sessions[1]) is None
