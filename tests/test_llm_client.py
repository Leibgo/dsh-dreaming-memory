"""LLM 客户端测试：JSON 解析容错。"""

from __future__ import annotations

from core.llm_client import _try_parse_json


def test_parse_plain_json_array():
    raw = '[{"type":"fact","content":"x"}]'
    data = _try_parse_json(raw)
    assert isinstance(data, list)
    assert len(data) == 1


def test_parse_markdown_fenced_json():
    raw = '''```json
[{"type":"fact","content":"x"}]
```'''
    data = _try_parse_json(raw)
    assert isinstance(data, list)
    assert len(data) == 1


def test_parse_json_with_surrounding_text():
    raw = '''Here are the memories:
[{"type":"fact","content":"x"}]
Hope this helps!'''
    data = _try_parse_json(raw)
    assert isinstance(data, list)
    assert len(data) == 1


def test_parse_json_object():
    raw = '{"type":"fact","content":"x"}'
    data = _try_parse_json(raw)
    assert isinstance(data, dict)


def test_parse_unparseable_returns_none():
    assert _try_parse_json("not json") is None
    assert _try_parse_json("") is None


def test_parse_empty_array():
    assert _try_parse_json("[]") == []


def test_parse_nested_json():
    raw = '[{"type":"fact","content":"x","tags":["a","b"]}]'
    data = _try_parse_json(raw)
    assert data[0]["tags"] == ["a", "b"]
