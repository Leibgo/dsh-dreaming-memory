"""脱敏：输入层 + 输出层兜底。

输入层 redact_input(Message) -> Message：处理喂给 extractor 的 content。
输出层 validate_output(memory_content, tags) -> (ok, hits)：writer 写入前扫一遍。

两层独立：输入层保护模型输入，输出层兜底模型可能漏过/重组的密钥。
验收标准"密钥/密码不入库"靠输出层保证，输入层降低模型接触面。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from adapters.protocol import Message


# 命名模式：可读，可配置
REDACTION_PATTERNS: dict[str, re.Pattern[str]] = {
    "api_key": re.compile(
        r"\b(?:sk|pk|rk|api[_-]?key)[-_]?[a-zA-Z0-9]{16,}\b",
        re.IGNORECASE,
    ),
    "password": re.compile(
        r"(?:password|passwd|pwd)[=:]\s*\S+",
        re.IGNORECASE,
    ),
    "token": re.compile(
        r"\b(?:Bearer|token|access[_-]?token|refresh[_-]?token)\s+[a-zA-Z0-9._\-]{16,}\b",
        re.IGNORECASE,
    ),
    "private_key": re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----"
    ),
    "cookie": re.compile(
        r"\b(?:cookie|set-cookie)[:=]\s*[a-zA-Z0-9._%\-]{16,}\b",
        re.IGNORECASE,
    ),
    # 中国大陆手机号
    "phone_cn": re.compile(r"\b1[3-9]\d{9}\b"),
    # 18 位身份证（粗匹配）
    "id_card_cn": re.compile(r"\b\d{17}[\dXx]\b"),
    # AWS access key id 样式
    "aws_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    # GitHub token 样式
    "github_token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36}\b"),
    # JWT
    "jwt": re.compile(r"\beyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\b"),
}


@dataclass
class RedactionHit:
    pattern_name: str
    matched: str  # 命中的原始片段


def _scan(text: str, names: Sequence[str] | None = None) -> list[RedactionHit]:
    names = names or list(REDACTION_PATTERNS.keys())
    hits: list[RedactionHit] = []
    for name in names:
        pat = REDACTION_PATTERNS.get(name)
        if not pat:
            continue
        for m in pat.finditer(text):
            hits.append(RedactionHit(pattern_name=name, matched=m.group()))
    return hits


def _replace(text: str, names: Sequence[str] | None = None) -> str:
    names = names or list(REDACTION_PATTERNS.keys())
    out = text
    for name in names:
        pat = REDACTION_PATTERNS.get(name)
        if not pat:
            continue
        out = pat.sub(f"[REDACTED:{name}]", out)
    return out


# ---- 输入层 ----

def redact_input(message: Message, patterns: Sequence[str] | None = None) -> Message:
    """输入层脱敏：返回新 Message，content 中命中的密钥替换为 [REDACTED:name]。

    原 message 不可变（dataclass frozen），返回新实例。
    """
    cleaned = _replace(message.content, patterns)
    if cleaned == message.content:
        return message
    return Message(
        id=message.id,
        session_id=message.session_id,
        role=message.role,
        content=cleaned,
        timestamp=message.timestamp,
        metadata=message.metadata,
    )


def redact_messages(
    messages: list[Message],
    patterns: Sequence[str] | None = None,
) -> list[Message]:
    return [redact_input(m, patterns) for m in messages]


# ---- 输出层兜底 ----

@dataclass
class OutputValidation:
    ok: bool
    hits: list[RedactionHit]


def validate_output(
    content: str,
    tags: list[str] | None = None,
    patterns: Sequence[str] | None = None,
) -> OutputValidation:
    """输出层校验：扫描 memory.content（+ tags 拼接）是否含密钥模式。

    命中即 ok=False，writer 拒写并记日志。
    """
    text = content + " " + " ".join(tags or [])
    hits = _scan(text, patterns)
    return OutputValidation(ok=len(hits) == 0, hits=hits)
