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


class OpenAICompatibleClient:
    """OpenAI 兼容 Chat Completions 客户端。

    用标准库 urllib，不依赖 openai SDK，离线安装方便。
    实现 extractor.LLMClient 的 complete(prompt) 协议。
    """

    def __init__(self, config: LLMConfig):
        self.config = config
        self._endpoint = f"{config.base_url.rstrip('/')}/chat/completions"

    def complete(self, prompt: str) -> str:
        """同步调用 chat completions，返回模型输出的文本。

        用 system prompt 强制 JSON 输出。如果模型返回的不是合法 JSON，
        extractor 的 _parse 会容错处理。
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
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return data["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            log.error("LLM API HTTP %d: %s", e.code, err_body[:300])
            raise RuntimeError(f"LLM API error {e.code}: {err_body[:200]}") from e
        except urllib.error.URLError as e:
            log.error("LLM API connection error: %s", e.reason)
            raise RuntimeError(f"LLM API connection error: {e.reason}") from e

    def complete_json(self, prompt: str) -> list | dict | None:
        """调用模型并尝试解析返回为 JSON。解析失败返回 None。"""
        raw = self.complete(prompt)
        return _try_parse_json(raw)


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
