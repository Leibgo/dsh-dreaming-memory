"""Extractor 测试：MockLLMClient 验证抽取、schema 校验、打分。"""

from __future__ import annotations

from adapters.protocol import Message
from core.extractor import Extractor, MockLLMClient, VALID_TYPES


def _msg(role: str, content: str, mid: str = "m1") -> Message:
    return Message(
        id=mid, session_id="s1", role=role, content=content,
        timestamp="2026-01-01T00:00:00", metadata={"seq": 1},
    )


def test_extract_empty_messages():
    ext = Extractor(MockLLMClient())
    assert ext.extract([]) == []


def test_extract_parses_json_array():
    response = '''[
      {"type": "user_preference", "content": "用户喜欢用 tabs 缩进", "confidence": 0.9, "tags": ["editor"]},
      {"type": "fact", "content": "项目用 Python 3.11", "confidence": 0.8, "tags": []}
    ]'''
    ext = Extractor(MockLLMClient(response))
    msgs = [_msg("user", "我喜欢用 tabs，项目用 Python 3.11")]
    memories = ext.extract(msgs)
    # 单批最多保留一条，user_preference(0.79) 高于 fact(0.48)
    assert len(memories) == 1
    assert memories[0].type == "user_preference"
    assert "tabs" in memories[0].content
    assert memories[0].confidence == 0.9
    # importance 打分：user_preference 默认 0.8，confidence=0.9 扣 0.01
    assert abs(memories[0].importance - 0.79) < 0.001


def test_extract_strips_markdown_fence():
    response = '''```json
[{"type": "fact", "content": "服务器 IP 10.0.0.1", "confidence": 0.7}]
```'''
    ext = Extractor(MockLLMClient(response))
    memories = ext.extract([_msg("user", "服务器 IP 10.0.0.1")])
    assert len(memories) == 1
    assert memories[0].type == "fact"


def test_extract_skips_invalid_type():
    response = '''[
      {"type": "user_preference", "content": "有效", "confidence": 0.9},
      {"type": "invalid_type", "content": "无效", "confidence": 0.9}
    ]'''
    ext = Extractor(MockLLMClient(response))
    memories = ext.extract([_msg("user", "test")])
    assert len(memories) == 1
    assert memories[0].type == "user_preference"


def test_extract_skips_empty_content():
    response = '''[
      {"type": "fact", "content": "", "confidence": 0.9},
      {"type": "fact", "content": "   ", "confidence": 0.9}
    ]'''
    ext = Extractor(MockLLMClient(response))
    memories = ext.extract([_msg("user", "test")])
    assert len(memories) == 0


def test_extract_fixes_confidence_out_of_range():
    response = '''[
      {"type": "fact", "content": "test", "confidence": 1.5},
      {"type": "fact", "content": "test2", "confidence": "not_a_number"}
    ]'''
    ext = Extractor(MockLLMClient(response))
    memories = ext.extract([_msg("user", "test")])
    # 单批只保留一条，被修正后的 confidence 应为 0.5
    assert len(memories) == 1
    assert memories[0].confidence == 0.5


def test_extract_stable_id():
    """相同 type+content 产生相同 id，便于去重。"""
    response = '[{"type": "fact", "content": "稳定内容", "confidence": 0.8}]'
    ext = Extractor(MockLLMClient(response))
    m1 = ext.extract([_msg("user", "test")])
    m2 = ext.extract([_msg("user", "test")])
    assert m1[0].id == m2[0].id


def test_extract_max_items_limit():
    response = '[{"type": "fact", "content": "内容", "confidence": 0.5}]'
    ext = Extractor(MockLLMClient(response), max_items_per_run=3, batch_size=1)
    msgs = [_msg("user", f"msg {i}", mid=f"m{i}") for i in range(10)]
    memories = ext.extract(msgs)
    assert len(memories) == 3


def test_extract_one_memory_per_batch_keeps_most_important():
    """同一批模型返回多条时，只保留 importance 最高的一条。"""
    response = '''[
      {"type": "fact", "content": "普通事实", "confidence": 0.9},
      {"type": "important_decision", "content": "重要决策", "confidence": 0.8}
    ]'''
    ext = Extractor(MockLLMClient(response), batch_size=2)
    msgs = [_msg("user", "a", mid="m1"), _msg("assistant", "b", mid="m2")]
    memories = ext.extract(msgs)
    assert len(memories) == 1
    assert memories[0].type == "important_decision"
    assert memories[0].content == "重要决策"
    assert memories[0].source_refs == ["s1:m1", "s1:m2"]


def test_extract_one_memory_per_batch_across_batches():
    """多次请求各产出一条，请求数对应最多记忆条数。"""
    response = '[{"type": "fact", "content": "x", "confidence": 0.5}]'
    ext = Extractor(MockLLMClient(response), batch_size=2)
    msgs = [_msg("user", f"msg {i}", mid=f"m{i}") for i in range(6)]
    memories = ext.extract(msgs)
    assert len(memories) == 3
    assert memories[0].source_refs == ["s1:m0", "s1:m1"]
    assert memories[1].source_refs == ["s1:m2", "s1:m3"]
    assert memories[2].source_refs == ["s1:m4", "s1:m5"]


def test_extract_correction_signal_boost():
    """content 含纠错信号，importance 加权。"""
    response = '[{"type": "user_preference", "content": "记住不要用 var", "confidence": 1.0}]'
    ext = Extractor(MockLLMClient(response))
    memories = ext.extract([_msg("user", "记住不要用 var")])
    assert len(memories) == 1
    # user_preference 默认 0.8 + 纠错 +0.1 = 0.9
    assert memories[0].importance == 0.9


def test_extract_handles_unparseable_output():
    ext = Extractor(MockLLMClient("not json at all"))
    memories = ext.extract([_msg("user", "test")])
    assert len(memories) == 0


def test_extract_source_refs_have_session_id():
    response = '[{"type": "fact", "content": "test", "confidence": 0.8}]'
    ext = Extractor(MockLLMClient(response))
    memories = ext.extract([_msg("user", "test")])
    assert memories[0].source_refs
    assert memories[0].source_refs[0].startswith("s1:")


def test_extract_source_refs_point_to_current_batch():
    """source_refs 应指向产生该记忆的那批消息，而不是 session 开头几条。"""
    response = '[{"type": "fact", "content": "x", "confidence": 0.5}]'
    ext = Extractor(MockLLMClient(response), batch_size=2)
    msgs = [_msg("user", f"msg {i}", mid=f"m{i}") for i in range(4)]
    memories = ext.extract(msgs)
    assert len(memories) == 2
    assert memories[0].source_refs == ["s1:m0", "s1:m1"]
    assert memories[1].source_refs == ["s1:m2", "s1:m3"]


def test_extract_batch_chunking():
    """消息数超过 batch_size 时分批调模型。"""
    from core.llm_client import LLMResponse

    class CountingMock:
        def __init__(self):
            self.calls = 0

        def complete(self, prompt: str) -> LLMResponse:
            self.calls += 1
            return LLMResponse(
                text='[{"type":"fact","content":"x","confidence":0.5}]',
                usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            )

    mock = CountingMock()
    ext = Extractor(mock, batch_size=5)
    msgs = [_msg("user", f"msg {i}", mid=f"m{i}") for i in range(12)]
    ext.extract(msgs)
    # 12 条 / batch_size=5 = 3 批
    assert mock.calls == 3
