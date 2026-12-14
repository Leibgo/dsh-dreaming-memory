#!/usr/bin/env python3
"""DSH 插件调用的入口：跑一轮 pipeline。

配置来源（二选一）：
  1. 命令行参数指定 yaml 文件：.venv/bin/python run_from_config.py /path/to/config.yaml
  2. stdin 读 JSON（兼容旧路径）：echo '{...}' | .venv/bin/python run_from_config.py

DSH 插件走路径 1，直接读 config.yaml，UI 编辑的配置保存时同步写该文件。
"""

from __future__ import annotations

import json
import logging
import signal
import sys
from pathlib import Path

import yaml

from core.config import build_pipeline_from_dict

log = logging.getLogger(__name__)


def _on_sigterm(signum, frame):
    """SIGTERM 不立即退出，等 pipeline 在批次边界看到 .interrupt 后自己停。

    直接退出可能在 index.json 写到一半时被砍，留下半截 JSON。
    这里只记日志，让当前批次跑完；Node 端超时后会补 SIGKILL 兜底。
    """
    log.warning("received SIGTERM, finish current batch then stop at next boundary")


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,  # 日志走 stderr，stdout 留给结果 JSON
    )

    # 停止按钮先写 .interrupt 再发 SIGTERM，这里接管 SIGTERM，避免写入被硬中断。
    signal.signal(signal.SIGTERM, _on_sigterm)

    config_dict = None
    error_msg = None

    # 优先走 argv[1] 指定的 yaml 文件
    if len(sys.argv) > 1:
        cfg_path = Path(sys.argv[1])
        if not cfg_path.exists():
            print(json.dumps({"ok": False, "error": f"config file not found: {cfg_path}"}))
            return 1
        try:
            config_dict = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            error_msg = f"invalid YAML config: {e}"
    else:
        # 兼容旧路径：从 stdin 读 JSON
        raw = sys.stdin.read()
        if not raw.strip():
            print(json.dumps({"ok": False, "error": "no config on stdin and no file argument"}))
            return 1
        try:
            config_dict = json.loads(raw)
        except json.JSONDecodeError as e:
            error_msg = f"invalid JSON config: {e}"

    if error_msg:
        print(json.dumps({"ok": False, "error": error_msg}))
        return 1

    if not isinstance(config_dict, dict):
        print(json.dumps({"ok": False, "error": "config must be a mapping at top level"}))
        return 1

    try:
        pipeline = build_pipeline_from_dict(config_dict)
        result = pipeline.run()
        # 结果序列化到 stdout，插件 Host 端从 child.stdout 读
        print(json.dumps({
            "ok": result.success,
            "result": {
                "sessions_read": result.sessions_read,
                "messages_read": result.messages_read,
                "batches_processed": result.batches_processed,
                "items_extracted": result.items_extracted,
                "items_after_dedup": result.items_after_dedup,
                "accepted": result.accepted,
                "conflicts": result.conflicts,
                "expired": result.expired,
                "decayed": result.decayed,
                "llm_calls": result.llm_calls,
                "prompt_tokens": result.prompt_tokens,
                "completion_tokens": result.completion_tokens,
                "total_tokens": result.total_tokens,
                "cost": round(result.cost, 6),
                "aborted_reason": result.aborted_reason,
                "errors": result.errors,
            },
        }, ensure_ascii=False))
        return 0 if result.success else 1
    except Exception as e:
        logging.exception("pipeline failed")
        print(json.dumps({"ok": False, "error": str(e)}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
