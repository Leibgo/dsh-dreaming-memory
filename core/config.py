"""配置加载 + 构建各组件。

从 config.yaml 读取配置，构建 adapter / extractor / writer / pipeline。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from adapters.deepseek_harness import DeepSeekHarnessAdapter
from core.extractor import Extractor, MockLLMClient
from core.llm_client import LLMConfig, OpenAICompatibleClient
from core.pipeline import DreamingPipeline
from core.writer import MemoryWriter


@dataclass
class Config:
    adapter: str = "deepseek_harness"
    adapter_config: dict = field(default_factory=dict)
    store_path: str = "./store"
    model: dict = field(default_factory=dict)
    redaction: dict = field(default_factory=dict)
    extraction: dict = field(default_factory=dict)
    deduper: dict = field(default_factory=dict)
    scheduler: dict = field(default_factory=dict)
    injection: dict = field(default_factory=dict)

    @classmethod
    def from_yaml(cls, path: str) -> "Config":
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


def build_adapter(config: Config) -> DeepSeekHarnessAdapter:
    """构建 DSH 适配器。"""
    if config.adapter != "deepseek_harness":
        raise ValueError(f"unsupported adapter: {config.adapter}")
    cfg = config.adapter_config
    return DeepSeekHarnessAdapter(
        dsh_home=cfg.get("dsh_home", "~/.dsh"),
        state_dir=cfg.get("state_dir", "~/.dsh"),
    )


def build_extractor(config: Config) -> Extractor:
    """构建 extractor。根据 model.provider 选择 LLM 客户端。"""
    model_cfg = config.model
    provider = model_cfg.get("provider", "mock")

    if provider == "mock":
        llm = MockLLMClient()
    elif provider in ("openai_compatible", "openai", "deepseek", "local"):
        llm = OpenAICompatibleClient(
            LLMConfig(
                base_url=model_cfg.get("base_url", "https://api.deepseek.com/v1"),
                api_key=os.environ.get(model_cfg.get("api_key_env", "LLM_API_KEY"), ""),
                model=model_cfg.get("name", "deepseek-chat"),
                temperature=model_cfg.get("temperature", 0.0),
                max_tokens=model_cfg.get("max_tokens", 4096),
                timeout=model_cfg.get("timeout", 60),
            )
        )
    else:
        raise ValueError(f"unsupported model provider: {provider}")

    ext_cfg = config.extraction
    return Extractor(
        llm=llm,
        max_items_per_run=ext_cfg.get("max_items_per_run", 50),
        batch_size=ext_cfg.get("batch_size", 30),
    )


def build_pipeline(config: Config) -> DreamingPipeline:
    """从配置构建完整 pipeline。"""
    adapter = build_adapter(config)
    extractor = build_extractor(config)
    writer = MemoryWriter(config.store_path)
    return DreamingPipeline(
        adapter=adapter,
        extractor=extractor,
        writer=writer,
        redaction_patterns=config.redaction.get("patterns"),
    )
