#!/usr/bin/env python3
"""dsh-dreaming-memory CLI 入口。

用法：
  # 用配置文件跑一轮
  python -m dreaming --config config.yaml run --once

  # 用环境变量传 API key
  LLM_API_KEY=sk-xxx python -m dreaming --config config.yaml run --once

  # 只读取不抽取（dry run，看增量消息）
  python -m dreaming --config config.yaml read

  # 注入测试：看当前 top-k 记忆
  python -m dreaming --config config.yaml inject "当前对话主题"
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from core.config import Config, build_pipeline, build_extractor, build_adapter
from core.writer import MemoryWriter
from core.retriever import retrieve
from core.injector import inject


def cmd_run(args):
    """执行一轮整理。"""
    cfg = Config.from_yaml(args.config)
    pipeline = build_pipeline(cfg)
    result = pipeline.run()
    print(f"done: {result}")
    if result.errors:
        print(f"errors: {result.errors}", file=sys.stderr)
        return 1
    return 0


def cmd_read(args):
    """只读增量消息，不抽取。"""
    cfg = Config.from_yaml(args.config)
    adapter = build_adapter(cfg)
    sessions = adapter.list_sessions()
    total = 0
    for s in sessions:
        cursor = adapter.get_cursor(s)
        msgs = adapter.read_messages(s, cursor)
        if msgs:
            print(f"\n=== {s.id} ({len(msgs)} new) ===")
            for m in msgs[:5]:
                print(f"  [{m.role}] {m.content[:80]}")
            if len(msgs) > 5:
                print(f"  ... ({len(msgs) - 5} more)")
            total += len(msgs)
    print(f"\ntotal new messages: {total}")
    return 0


def cmd_inject(args):
    """打印当前 top-k 记忆。"""
    cfg = Config.from_yaml(args.config)
    writer = MemoryWriter(cfg.store_path)
    memories = list(writer.load_index().values())
    inj_cfg = cfg.injection
    text = inject(
        memories,
        top_k=inj_cfg.get("top_k", 8),
        types=inj_cfg.get("types"),
        min_importance=inj_cfg.get("min_importance", 0.0),
    )
    if text:
        print(text)
    else:
        print("(no active memories)")
    return 0


def cmd_list(args):
    """列出所有记忆。"""
    cfg = Config.from_yaml(args.config)
    writer = MemoryWriter(cfg.store_path)
    memories = list(writer.load_index().values())
    if not memories:
        print("(empty)")
        return 0
    memories.sort(key=lambda m: -m.importance)
    for m in memories:
        print(f"[{m.status:20s}] [{m.type:20s}] imp={m.importance:.2f} {m.content[:60]}")
    print(f"\ntotal: {len(memories)}")
    return 0


def main():
    parser = argparse.ArgumentParser(
        prog="dreaming",
        description="dsh-dreaming-memory: 本地离线记忆整理",
    )
    parser.add_argument(
        "--config", default="config.yaml", help="配置文件路径（默认 config.yaml）"
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="详细日志"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="执行一轮整理")
    p_run.add_argument("--once", action="store_true", help="只跑一次（默认）")
    p_run.set_defaults(func=cmd_run)

    p_read = sub.add_parser("read", help="只读增量消息")
    p_read.set_defaults(func=cmd_read)

    p_inject = sub.add_parser("inject", help="打印当前可注入记忆")
    p_inject.add_argument("topic", nargs="?", help="当前对话主题")
    p_inject.set_defaults(func=cmd_inject)

    p_list = sub.add_parser("list", help="列出所有记忆")
    p_list.set_defaults(func=cmd_list)

    args = parser.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
