"""脱敏测试：输入层 + 输出层兜底。

关键点：
  1. 输入层替换密钥为 [REDACTED:name]
  2. 输出层校验命中则 ok=False，writer 拒写
"""

from __future__ import annotations

from adapters.protocol import Message
from core.redactor import redact_input, validate_output


def _msg(content: str) -> Message:
    return Message(id="m1", session_id="s1", role="user", content=content, timestamp="2026-01-01T00:00:00")


def test_redact_api_key():
    m = _msg("my key is sk-1234567890abcdef for openai")
    out = redact_input(m)
    assert "sk-1234567890abcdef" not in out.content
    assert "[REDACTED:api_key]" in out.content


def test_redact_password():
    m = _msg("password=hunter2please")
    out = redact_input(m)
    assert "hunter2please" not in out.content


def test_redact_private_key():
    m = _msg("-----BEGIN RSA PRIVATE KEY-----\nMIIE...")
    out = redact_input(m)
    assert "[REDACTED:private_key]" in out.content


def test_redact_phone_cn():
    m = _msg("call me at 13812345678 today")
    out = redact_input(m)
    assert "13812345678" not in out.content
    assert "[REDACTED:phone_cn]" in out.content


def test_redact_id_card_cn():
    m = _msg("id is 110101199001011234")
    out = redact_input(m)
    assert "110101199001011234" not in out.content


def test_redact_jwt():
    m = _msg("Bearer eyJabcdefghij.abcdefghij.abcdefghij")
    out = redact_input(m)
    assert "eyJabcdefghij.abcdefghij.abcdefghij" not in out.content


def test_redact_no_hit_returns_same():
    m = _msg("just normal text no secrets")
    out = redact_input(m)
    assert out.content == m.content
    assert out is m  # 无命中返回原对象


def test_validate_output_clean():
    v = validate_output("user prefers tabs over spaces", ["editor"])
    assert v.ok is True
    assert v.hits == []


def test_validate_output_rejects_secret():
    v = validate_output("token is sk-1234567890abcdef", [])
    assert v.ok is False
    assert len(v.hits) >= 1


def test_validate_output_checks_tags():
    # content 干净但 tags 含密钥
    v = validate_output("normal content", ["sk-1234567890abcdef"])
    assert v.ok is False
