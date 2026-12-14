"""OpenAI 兼容格式的 LLM 客户端。

支持任何兼容 OpenAI Chat Completions API 的端点：
  - OpenAI 官方
  - DeepSeek API (api.deepseek.com)
  - 本地 ollama (localhost:11434/v1)
  - vLLM / lmdeploy / 其他推理框架

配置：
  base_url: API 端点，如 https://api.deepseek.com/v1
  api_key: API key
  model: 模型名，如 deepseek-chat
  temperature: 0（抽取任务用 0 或低温）
  timeout: 请求超时秒
"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.request
import urllib.error
from dataclasses import dataclass, field

log = logging.getLogger(__name__)


@dataclass
class LLMConfig:
    base_url: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    model: str = "deepseek-chat"
    temperature: float = 0.0
    max_tokens: int = 4096
    timeout: int = 60
    max_retries: int = 5          # 429/5xx 最多重试次数
    base_backoff: float = 2.0     # 退避基数（秒），指数增长


@dataclass
class LLMResponse:
    """LLM 调用结果：文本 + token usage。

    usage 是 OpenAI 兼容格式：{"prompt_tokens": N, "completion_tokens": M, "total_tokens": T}
    离线 mock 或异常时 usage 可能为空 dict。
    """

    text: str
    usage: dict = field(default_factory=dict)

    def __str__(self) -> str:
        return self.text


class OpenAICompatibleClient:
    """OpenAI 兼容 Chat Completions 客户端。

    用标准库 urllib，不依赖 openai SDK，离线安装方便。
    实现 extractor.LLMClient 的 complete(prompt) 协议。
    """

    def __init__(self, config: LLMConfig):
        self.config = config
        self._endpoint = f"{config.base_url.rstrip('/')}/chat/completions"

    def complete(self, prompt: str) -> LLMResponse:
        """同步调用 chat completions，返回 LLMResponse(text, usage)。

        用 system prompt 强制 JSON 输出。如果模型返回的不是合法 JSON，
        extractor 的 _parse 会容错处理。

        429 / 5xx 自动退避重试：优先读服务端 Retry-After / JSON 里的
        "Retry after Ns"，否则指数退避。
        """
        payload = {
            "model": self.config.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a memory extraction assistant. "
                        "Extract durable, worth-remembering information from conversations. "
                        "Output ONLY a JSON array, no markdown fences, no explanation. "
                        "Skip small talk and transient details."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self._endpoint,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.config.api_key}",
            },
            method="POST",
        )

        max_retries = self.config.max_retries
        base_backoff = self.config.base_backoff
        last_err: Exception | None = None

        for attempt in range(max_retries + 1):
            try:
                with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    text = data["choices"][0]["message"]["content"]
                    usage = data.get("usage") or {}
                    return LLMResponse(text=text, usage=usage)
            except urllib.error.HTTPError as e:
                err_body = e.read().decode("utf-8", errors="replace")
                retryable = e.code == 429 or 500 <= e.code < 600
                if not retryable or attempt >= max_retries:
                    log.error("LLM API HTTP %d: %s", e.code, err_body[:300])
                    raise RuntimeError(
                        f"LLM API error {e.code}: {err_body[:200]}"
                    ) from e

                # 429 优先用 Retry-After header，其次从 body 文本抽 "Retry after Ns"
                wait = _extract_retry_after(e.headers, err_body)
                if wait is None:
                    # 指数退避：base * 2^attempt，加一点抖动避免雷同
                    wait = base_backoff * (2 ** attempt)
                log.warning(
                    "LLM API HTTP %d (attempt %d/%d): backing off %.1fs",
                    e.code,
                    attempt + 1,
                    max_retries,
                    wait,
                )
                time.sleep(wait)
                last_err = e
                continue
            except urllib.error.URLError as e:
                if attempt >= max_retries:
                    log.error("LLM API connection error: %s", e.reason)
                    raise RuntimeError(
                        f"LLM API connection error: {e.reason}"
                    ) from e
                wait = base_backoff * (2 ** attempt)
                log.warning(
                    "LLM API connection error (attempt %d/%d): %s, retrying in %.1fs",
                    attempt + 1,
                    max_retries,
                    e.reason,
                    wait,
                )
                time.sleep(wait)
                last_err = e
                continue

        # 理论上不会走到这里，兜底
        raise RuntimeError(f"LLM API exhausted retries: {last_err}")

    def complete_json(self, prompt: str) -> tuple[list | dict | None, dict]:
        """调用模型并尝试解析返回为 JSON。返回 (parsed, usage)。

        解析失败 parsed 返回 None，usage 仍带 token 计数。
        """
        resp = self.complete(prompt)
        parsed = _try_parse_json(resp.text)
        return parsed, resp.usage


def _try_parse_json(raw: str) -> list | dict | None:
    """容错 JSON 解析：直接 parse → 找 [..] / {..} 片段 → 去 markdown fence。"""
    raw = raw.strip()
    # 去 markdown code fence
    if raw.startswith("```"):
        lines = raw.splitlines()
        # 去掉首行 ```json 和末尾 ```
        lines = [ln for ln in lines if not ln.strip().startswith("```")]
        raw = "\n".join(lines).strip()
    # 直接 parse
    try:
        data = json.loads(raw)
        return data if isinstance(data, (list, dict)) else None
    except json.JSONDecodeError:
        pass
    # 找 JSON 数组片段
    start = raw.find("[")
    end = raw.rfind("]")
    if start != -1 and end != -1 and end > start:
        try:
            data = json.loads(raw[start : end + 1])
            if isinstance(data, list):
                return data
        except json.JSONDecodeError:
            pass
    # 找 JSON 对象片段
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            data = json.loads(raw[start : end + 1])
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    return None


def _extract_retry_after(headers, body: str) -> float | None:
    """从 Retry-After header 或 response body 文本里抽退避秒数。

    DeepSeek API 的 429 body 形如：
      {"error":{"message":"... Retry after 20s.", ...}}
    没有标准 Retry-After header，需要从 body 文本里抽。
    """
    # 1. 标准 Retry-After header
    if headers is not None:
        ra = headers.get("Retry-After")
        if ra:
            try:
                return float(ra)
            except ValueError:
                pass
    # 2. 从 body 文本抽 "Retry after Ns" / "retry after N sec" 等
    if body:
        m = re.search(r"[Rr]etry\s*[Aa]fter\s*(\d+(?:\.\d+)?)\s*[sS]?", body)
        if m:
            return float(m.group(1))
    return None
