"""Extractor：调模型从对话中抽取 memory，校验 schema 后打分。

流程：
  messages → redactor(输入层脱敏) → build_prompt → llm.complete → parse JSON
  → schema 校验 → Memory 构建 → scorer 打分

输出必须符合 schemas/memory.schema.json 的 type 枚举。
不支持 response_format JSON mode 的模型靠 prompt 约束 + 容错解析兜底。
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Protocol

from adapters.protocol import Message
from core.llm_client import LLMResponse
from core.scorer import score
from core.writer import Memory

log = logging.getLogger(__name__)

# type 枚举，与 schema 对齐
VALID_TYPES = {
    "user_preference",
    "project_convention",
    "important_decision",
    "long_term_goal",
    "todo",
    "fact",
}


class LLMClient(Protocol):
    """LLM 客户端接口：输入 prompt，返回 LLMResponse(text, usage)。"""

    def complete(self, prompt: str) -> LLMResponse: ...


def _build_prompt(messages: list[Message]) -> str:
    """拼抽取 prompt。给消息 + type 枚举 + 输出约束。"""
    convo = "\n".join(f"[{m.role}] {m.content}" for m in messages)
    return f"""从以下对话中抽取值得长期记忆的信息。

只抽取这些类型：
- user_preference: 用户明确表达的偏好（如"我喜欢用 tabs"、"别用 var"）
- project_convention: 项目约定（如"代码风格用 black"、"提交前跑测试"）
- important_decision: 重要决策（如"选 PostgreSQL 不选 MySQL"）
- long_term_goal: 长期目标（如"今年要把这个项目开源"）
- todo: 待办事项（如"明天要部署到生产"）
- fact: 客观事实（如"服务器 IP 是 10.0.0.1"、"项目用 Python 3.11"）

规则：
- 每批最多抽取 1 条最值得长期记忆的信息；有多个候选时保留最重要的那条。
- 如果本批没有值得长期记忆的信息，输出空数组 []。
- 闲聊、问候、客套不抽。
- 同一信息只抽一条，合并到最具体的 type。
- content 用简洁陈述句，不含密钥密码（已脱敏）。
- confidence: 0.0-1.0，用户显式说的高，推断的低。

输出格式：JSON 数组（0 或 1 个元素），元素结构：
{{"type": "类型", "content": "陈述句", "confidence": 0.0, "tags": ["可选标签"]}}

只输出 JSON 数组，不要 markdown fence，不要解释。

对话：
{convo}
"""


class ExtractionError(Exception):
    """抽取过程中的可恢复错误。"""


class Extractor:
    """调模型抽取 memory，校验 schema 后打分。

    分批策略：messages 按 batch_size 分批，每批独立抽取并最多保留一条最重要的记忆，
    批次间不去重（deduper 在 pipeline 层统一跑）。
    """

    def __init__(
        self,
        llm: LLMClient,
        max_items_per_run: int = 50,
        batch_size: int = 30,
    ):
        self.llm = llm
        self.max_items = max_items_per_run
        self.batch_size = batch_size
        # 本次 run 累计的 token usage + 调用次数，pipeline 读走后 reset
        self.usage_accum: dict[str, int] = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        self.call_count: int = 0

    def reset_usage(self) -> None:
        """每次 run 开始前由 pipeline 调用，清零累计。"""
        self.usage_accum = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        self.call_count = 0

    def extract(self, messages: list[Message]) -> list[Memory]:
        """从一批消息抽取 memory，返回打分后的 Memory 列表。

        按 batch_size 分批调模型，合并结果，截断到 max_items_per_run。
        """
        if not messages:
            return []
        memories: list[Memory] = []
        for batch_memories, batch_msgs in self.extract_iter(messages):
            memories.extend(batch_memories)
        return memories[: self.max_items]

    def extract_iter(self, messages: list[Message]):
        """生成器：按 batch_size 分批调模型，每批 yield (memories, batch_messages)。

        让 pipeline 可以逐批写入 index.json + 推进 cursor，中断不丢已处理结果。
        LLM 调用失败（重试耗尽）直接 raise，由 pipeline 决定终止还是跳过，
        不在这里静默吞掉——避免失败批次被 cursor 跳过导致永久丢数据。
        """
        if not messages:
            return
        session_id = messages[0].session_id
        for i in range(0, len(messages), self.batch_size):
            batch = messages[i : i + self.batch_size]
            items = self._extract_batch(batch)
            log.info(
                "extracted %d items from batch %d (msgs %d-%d)",
                len(items),
                i // self.batch_size,
                i,
                i + len(batch) - 1,
            )
            # 构建 Memory + 打分
            memories = []
            for it in items:
                mem = self._build_memory(it, session_id, batch)
                if mem is not None:
                    memories.append(mem)
            # 每批最多产出一条：模型多返回时保留 importance 最高的那条。
            # 这样请求次数与记忆条数基本对应，避免一批里灌进很多条。
            if len(memories) > 1:
                kept = max(memories, key=lambda m: (m.importance, m.confidence))
                log.info(
                    "batch %d: keep 1 of %d memories (importance=%.3f)",
                    i // self.batch_size,
                    len(memories),
                    kept.importance,
                )
                memories = [kept]
            yield memories, batch

    def _extract_batch(self, batch: list[Message]) -> list[dict]:
        """抽取一个 batch，返回原始 dict 列表（未校验）。"""
        prompt = _build_prompt(batch)
        resp = self.llm.complete(prompt)
        raw = resp.text if isinstance(resp, LLMResponse) else str(resp)
        # 累计 token usage（OpenAI 兼容格式）
        usage = resp.usage if isinstance(resp, LLMResponse) else {}
        self.call_count += 1
        for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
            v = usage.get(k)
            if isinstance(v, (int, float)):
                self.usage_accum[k] += int(v)
        items = self._parse(raw)
        # 校验每个 item
        valid: list[dict] = []
        for it in items:
            if self._validate_item(it):
                valid.append(it)
            else:
                log.debug("skip invalid item: %s", it)
        return valid

    def _parse(self, raw: str) -> list[dict]:
        """解析模型输出为 dict 列表。容错：去 fence、找 [..] 片段。"""
        raw = raw.strip()
        # 去 markdown code fence
        if raw.startswith("```"):
            lines = raw.splitlines()
            lines = [ln for ln in lines if not ln.strip().startswith("```")]
            raw = "\n".join(lines).strip()
        # 直接 parse
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                return data
        except json.JSONDecodeError:
            pass
        # 找 [ ... ] 片段
        start = raw.find("[")
        end = raw.rfind("]")
        if start != -1 and end != -1 and end > start:
            try:
                data = json.loads(raw[start : end + 1])
                if isinstance(data, list):
                    return data
            except json.JSONDecodeError:
                pass
        log.warning("failed to parse LLM output as JSON array, raw[:200]=%s", raw[:200])
        return []

    def _validate_item(self, item: dict) -> bool:
        """校验单个抽取结果的基本字段。"""
        if not isinstance(item, dict):
            return False
        type_ = item.get("type")
        if type_ not in VALID_TYPES:
            log.debug("invalid type: %s", type_)
            return False
        content = item.get("content")
        if not isinstance(content, str) or not content.strip():
            return False
        confidence = item.get("confidence", 0.5)
        try:
            c = float(confidence)
            if not 0.0 <= c <= 1.0:
                item["confidence"] = 0.5  # 修正越界值
        except (TypeError, ValueError):
            item["confidence"] = 0.5
        if not isinstance(item.get("tags", []), list):
            item["tags"] = []
        return True

    def _build_memory(
        self,
        item: dict,
        session_id: str,
        messages: list[Message],
    ) -> Memory | None:
        """从校验过的 dict 构建 Memory，生成稳定 id。"""
        type_ = item["type"]
        content = item["content"]
        confidence = float(item.get("confidence", 0.5))
        tags = item.get("tags", [])

        # source_refs：指向真正送进模型的这一批消息，便于回查原话。
        # 传入的 messages 就是当前 batch，不再取整个 session 的前几条。
        refs = [f"{session_id}:{m.id}" for m in messages if m.content]

        # 稳定 id：hash(type + content)，避免重复抽取产生新 id
        import hashlib
        id_source = f"{type_}:{content}"
        stable_id = hashlib.sha256(id_source.encode("utf-8")).hexdigest()[:16]

        return Memory(
            id=stable_id,
            type=type_,
            content=content,
            source_refs=refs,
            confidence=confidence,
            importance=score(type_, content, confidence),
            status="active",
            tags=tags,
        )


class MockLLMClient:
    """测试用：返回预设的 JSON，不调模型。带假 usage 便于测试费用统计。"""

    def __init__(self, response: str = "[]"):
        self._response = response

    def complete(self, prompt: str) -> LLMResponse:
        return LLMResponse(
            text=self._response,
            usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        )
