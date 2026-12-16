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
from core.embedding_client import EmbeddingConfig, OpenAICompatibleEmbedder
from core.pipeline import DreamingPipeline
from core.writer import MemoryWriter
from core.interrupt import InterruptSignal
from core.budget import BudgetConfig, BudgetTracker
from core.audit import AuditLogger
from core.index_sync import IndexSync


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
    budget: dict = field(default_factory=dict)
    embedding: dict = field(default_factory=dict)

    @classmethod
    def from_yaml(cls, path: str) -> "Config":
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})

    @classmethod
    def from_dict(cls, data: dict) -> "Config":
        """从 dict 构建（DSH 插件调用路径，不走 yaml 文件）。"""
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
    """构建 extractor。根据 model.provider 选择 LLM 客户端。

    api_key 优先级：model.api_key（插件直传）> 环境变量（api_key_env）。
    """
    model_cfg = config.model
    provider = model_cfg.get("provider", "mock")

    if provider == "mock":
        llm = MockLLMClient()
    else:
        # 不限制 provider：任何值都按 OpenAI 兼容端点处理，
        # base_url + api_key + model 由配置决定，provider 名只是个标签。
        api_key = model_cfg.get("api_key", "")
        if not api_key:
            api_key = os.environ.get(model_cfg.get("api_key_env", "LLM_API_KEY"), "")
        llm = OpenAICompatibleClient(
            LLMConfig(
                base_url=model_cfg.get("base_url", "https://api.deepseek.com/v1"),
                api_key=api_key,
                model=model_cfg.get("name", "deepseek-chat"),
                temperature=model_cfg.get("temperature", 0.0),
                max_tokens=model_cfg.get("max_tokens", 4096),
                timeout=model_cfg.get("timeout", 60),
                max_retries=model_cfg.get("max_retries", 5),
                base_backoff=model_cfg.get("base_backoff", 2.0),
            )
        )

    ext_cfg = config.extraction
    return Extractor(
        llm=llm,
        max_items_per_run=ext_cfg.get("max_items_per_run", 50),
        batch_size=ext_cfg.get("batch_size", 30),
    )


def build_embedder(config: Config) -> OpenAICompatibleEmbedder | None:
    """构建 Embedding 客户端。

    未配置 embedding 段、mode=off、或 enabled=false 时返回 None。
    """
    if not config.embedding:
        return None
    emb_cfg = EmbeddingConfig.from_dict(config.embedding)
    if not emb_cfg.enabled or emb_cfg.mode == "off":
        return None
    return OpenAICompatibleEmbedder(emb_cfg)


def build_pipeline(config: Config) -> DreamingPipeline:
    """从配置构建完整 pipeline。

    注入运行安全组件：
    - InterruptSignal：<store_path>/.interrupt 文件信号
    - BudgetTracker：从 budget 配置构建，费用 + 请求次数上限
    - AuditLogger：<store_path>/audit.jsonl
    - IndexSync：写完后同步向量/BM25 派生索引
    """
    adapter = build_adapter(config)
    extractor = build_extractor(config)
    writer = MemoryWriter(config.store_path)

    # 中断信号文件放 store 目录下
    interrupt = InterruptSignal(f"{config.store_path}/.interrupt")

    # 预算熔断
    budget_cfg = BudgetConfig.from_dict(config.budget)
    budget = BudgetTracker(budget_cfg)

    # 审计日志
    audit = AuditLogger(config.store_path)

    # 派生检索索引同步（embedding 不可用时仍同步 BM25）
    embedder = build_embedder(config)
    index_sync = IndexSync(config.store_path, embedder=embedder)

    return DreamingPipeline(
        adapter=adapter,
        extractor=extractor,
        writer=writer,
        redaction_patterns=config.redaction.get("patterns"),
        interrupt=interrupt,
        budget=budget,
        audit=audit,
        index_sync=index_sync,
    )


def build_pipeline_from_dict(data: dict) -> DreamingPipeline:
    """从 dict 配置直接构建 pipeline（DSH 插件调用路径）。

    插件把 Config schema 的值传进来，不走 yaml 文件。
    data 结构和 config.yaml 一致：
      {
        "adapter_config": {"dsh_home": "~/.dsh", "state_dir": "..."},
        "store_path": "./store",
        "model": {"provider": "deepseek", "base_url": "...", "name": "...", "api_key": "..."},
        "extraction": {"batch_size": 5, "max_items_per_run": 200},
        "redaction": {"patterns": [...]},
        ...
      }
    """
    config = Config.from_dict(data)
    return build_pipeline(config)
