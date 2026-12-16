"""OpenAI 兼容格式的 Embedding 客户端。

对接本地部署的 BGE 等模型（兼容 /v1/embeddings）：
  - FlagEmbedding / TEI / ollama embeddings / 自建 FastAPI

查询侧对 BGE-zh 加指令前缀；document 侧不加。
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Protocol, Sequence

log = logging.getLogger(__name__)

# BGE 中文检索模型官方 query 指令前缀
BGE_ZH_QUERY_PREFIX = "为这个句子生成表示以用于检索："


@dataclass
class EmbeddingConfig:
    enabled: bool = True
    mode: str = "remote"  # off | local | remote
    base_url: str = "http://127.0.0.1:8765/v1"
    model: str = "BAAI/bge-small-zh-v1.5"
    api_key: str = ""
    api_key_env: str = "EMBEDDING_API_KEY"
    timeout: int = 30
    batch_size: int = 32
    # True 时对 query 加 BGE-zh 前缀；document 始终不加
    query_instruction: bool = True
    local_port: int = 8765
    hf_endpoint: str = ""

    @classmethod
    def from_dict(cls, d: dict | None) -> "EmbeddingConfig":
        d = d or {}
        mode = str(d.get("mode") or "").strip().lower()
        if not mode:
            # 兼容旧配置：只有 enabled
            mode = "remote" if d.get("enabled", True) else "off"
        if mode not in ("off", "local", "remote"):
            mode = "off"
        enabled = bool(d.get("enabled", True)) and mode != "off"
        port = int(d.get("local_port", 8765) or 8765)
        default_url = f"http://127.0.0.1:{port}/v1"
        return cls(
            enabled=enabled,
            mode=mode,
            base_url=d.get("base_url") or default_url,
            model=d.get("model", "BAAI/bge-small-zh-v1.5"),
            api_key=d.get("api_key", ""),
            api_key_env=d.get("api_key_env", "EMBEDDING_API_KEY"),
            timeout=int(d.get("timeout", 30)),
            batch_size=int(d.get("batch_size", 32)),
            query_instruction=bool(d.get("query_instruction", True)),
            local_port=port,
            hf_endpoint=d.get("hf_endpoint", "") or "",
        )


class Embedder(Protocol):
    """Embedding 协议：embed_query / embed_documents。"""

    model: str

    def embed_query(self, text: str) -> list[float]:
        ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        ...


class OpenAICompatibleEmbedder:
    """OpenAI 兼容 /embeddings 客户端（标准库 urllib，无额外 SDK）。"""

    def __init__(self, config: EmbeddingConfig):
        self.config = config
        self.model = config.model
        self._endpoint = f"{config.base_url.rstrip('/')}/embeddings"
        api_key = config.api_key
        if not api_key:
            api_key = os.environ.get(config.api_key_env, "")
        self._api_key = api_key

    def embed_query(self, text: str) -> list[float]:
        """嵌入检索 query；BGE-zh 默认加指令前缀。"""
        prepared = text
        if self.config.query_instruction:
            prepared = f"{BGE_ZH_QUERY_PREFIX}{text}"
        return self._embed_batch([prepared])[0]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """嵌入文档 / memory content；不加 query 前缀。"""
        if not texts:
            return []
        out: list[list[float]] = []
        bs = max(1, self.config.batch_size)
        for i in range(0, len(texts), bs):
            chunk = list(texts[i : i + bs])
            out.extend(self._embed_batch(chunk))
        return out

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        payload = {"model": self.config.model, "input": texts}
        body = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        req = urllib.request.Request(
            self._endpoint, data=body, headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            log.error("Embedding API HTTP %d: %s", e.code, err_body[:300])
            raise RuntimeError(
                f"Embedding API error {e.code}: {err_body[:200]}"
            ) from e
        except urllib.error.URLError as e:
            log.error("Embedding API connection error: %s", e.reason)
            raise RuntimeError(f"Embedding API connection error: {e.reason}") from e

        items = data.get("data") or []
        # OpenAI 格式按 index 排序，防止乱序
        items = sorted(items, key=lambda x: x.get("index", 0))
        if len(items) != len(texts):
            raise RuntimeError(
                f"Embedding API returned {len(items)} vectors for {len(texts)} inputs"
            )
        return [list(it["embedding"]) for it in items]


class MockEmbedder:
    """测试用 embedder：按字符 bag-of-ords 生成固定维稀疏向量。"""

    def __init__(self, dim: int = 32, model: str = "mock"):
        self.dim = dim
        self.model = model

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for ch in text.lower():
            v[ord(ch) % self.dim] += 1.0
        # L2 normalize
        norm = sum(x * x for x in v) ** 0.5
        if norm > 0:
            v = [x / norm for x in v]
        return v
