"""Extractor 骨架：调用本地模型，要求输出符合 memory.schema.json 的 JSON。

M2 实现：拼 prompt → 调本地模型（如 ollama / 小模型）→ 校验 JSON schema。
MVP 先留接口 + 一个 mock 实现，等确认本地模型选型后接真实推理。
"""

from __future__ import annotations

import json
import uuid
from typing import Protocol

from adapters.protocol import Message
from core.scorer import score
from core.writer import Memory


class LLMClient(Protocol):
    """本地模型客户端接口。"""

    def complete(self, prompt: str) -> str: ...


def _build_prompt(messages: list[Message]) -> str:
    """拼抽取 prompt：给消息 + schema 约束，要求输出 JSON 数组。"""
    convo = "\n".join(f"[{m.role}] {m.content}" for m in messages)
    return f"""从以下对话中抽取值得长期记忆的信息。只输出 JSON 数组，每个元素：
{{"type": "user_preference|project_convention|important_decision|long_term_goal|todo|fact", "content": "...", "confidence": 0.0-1.0, "tags": []}}

规则：
- content 不含密钥/密码（已脱敏）。
- 闲聊不抽。
- 同一信息只抽一条。

对话：
{convo}

输出 JSON 数组："""


class Extractor:
    """调模型抽取 memory，校验 schema 后打分。"""

    def __init__(self, llm: LLMClient, max_items_per_run: int = 50):
        self.llm = llm
        self.max_items = max_items_per_run

    def extract(self, messages: list[Message]) -> list[Memory]:
        """从一批消息抽取 memory，返回打分后的 Memory 列表。"""
        if not messages:
            return []
        prompt = _build_prompt(messages)
        raw = self.llm.complete(prompt)
        items = self._parse(raw)
        memories: list[Memory] = []
        for it in items[: self.max_items]:
            type_ = it.get("type", "fact")
            content = it.get("content", "")
            confidence = float(it.get("confidence", 0.5))
            tags = it.get("tags", [])
            session_id = messages[0].session_id
            memories.append(
                Memory(
                    id=str(uuid.uuid4()),
                    type=type_,
                    content=content,
                    source_refs=[f"{session_id}:{m.id}" for m in messages if content and m.content],
                    confidence=confidence,
                    importance=score(type_, content, confidence),
                    status="active",
                    tags=tags,
                )
            )
        return memories

    def _parse(self, raw: str) -> list[dict]:
        """解析模型输出为 dict 列表。容错：尝试抽取 JSON 数组片段。"""
        raw = raw.strip()
        # 尝试直接 parse
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                return data
        except json.JSONDecodeError:
            pass
        # 尝试找 [ ... ] 片段
        start = raw.find("[")
        end = raw.rfind("]")
        if start != -1 and end != -1 and end > start:
            try:
                data = json.loads(raw[start : end + 1])
                if isinstance(data, list):
                    return data
            except json.JSONDecodeError:
                pass
        return []


class MockLLMClient:
    """测试用：不调模型，返回空。真实场景替换成 ollama 等。"""

    def complete(self, prompt: str) -> str:
        return "[]"
