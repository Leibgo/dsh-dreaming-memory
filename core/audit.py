"""审计日志：每次 run 记录一条，持久化到 store/audit.jsonl。

每条记录：run_id、时间、session 数、消息数、批次数、LLM 调用次数、
token 数、费用、耗时、是否成功、中断原因、errors。

jsonl 格式，一行一条 JSON，方便 tail / grep / 流式读取。
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def gen_run_id() -> str:
    """生成 run_id：本地时间戳 + 短 uuid，便于排序和去重。"""
    ts = datetime.now().astimezone().strftime("%Y%m%d%H%M%S")
    short = uuid.uuid4().hex[:8]
    return f"{ts}-{short}"


class AuditLogger:
    """审计日志写入器。

    pipeline run 开始时 create_record()，结束时 finalize_record()。
    finalize 写一行到 jsonl 文件。
    """

    def __init__(self, store_path: str | Path):
        self.store_path = Path(store_path)
        self.log_file = self.store_path / "audit.jsonl"

    def create_record(self) -> dict[str, Any]:
        """run 开始时创建一条记录。"""
        return {
            "run_id": gen_run_id(),
            "started_at": now_iso(),
            "start_epoch": time.time(),
        }

    def finalize_record(
        self,
        record: dict[str, Any],
        *,
        sessions_read: int = 0,
        messages_read: int = 0,
        batches_processed: int = 0,
        llm_calls: int = 0,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        cost: float = 0.0,
        items_extracted: int = 0,
        items_after_dedup: int = 0,
        accepted: int = 0,
        conflicts: int = 0,
        expired: int = 0,
        decayed: int = 0,
        success: bool = True,
        aborted_reason: str | None = None,
        errors: list[str] | None = None,
    ) -> dict[str, Any]:
        """补全记录字段并写入 jsonl。返回写入的完整记录。"""
        record["finished_at"] = now_iso()
        record["duration_seconds"] = round(time.time() - record.get("start_epoch", time.time()), 2)
        record["sessions_read"] = sessions_read
        record["messages_read"] = messages_read
        record["batches_processed"] = batches_processed
        record["llm_calls"] = llm_calls
        record["prompt_tokens"] = prompt_tokens
        record["completion_tokens"] = completion_tokens
        record["total_tokens"] = total_tokens
        record["cost"] = round(cost, 6)
        record["items_extracted"] = items_extracted
        record["items_after_dedup"] = items_after_dedup
        record["accepted"] = accepted
        record["conflicts"] = conflicts
        record["expired"] = expired
        record["decayed"] = decayed
        record["success"] = success
        record["aborted_reason"] = aborted_reason
        record["errors"] = errors or []

        self._append(record)
        return record

    def _append(self, record: dict[str, Any]) -> None:
        """追加一行 JSON 到 audit.jsonl。"""
        self.store_path.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False)
        with self.log_file.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def query(
        self,
        *,
        status: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """查询审计日志。

        status: "success" | "failed" | "aborted" | None（全部）
        since/until: ISO 时间字符串，按 started_at 过滤
        limit: 最多返回条数（从最新往前数）
        """
        if not self.log_file.exists():
            return []

        records: list[dict[str, Any]] = []
        with self.log_file.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue

                # status 过滤
                if status:
                    if status == "success" and not rec.get("success"):
                        continue
                    if status == "failed" and rec.get("success"):
                        continue
                    if status == "aborted" and not rec.get("aborted_reason"):
                        continue

                # 时间过滤
                started = rec.get("started_at", "")
                if since and started < since:
                    continue
                if until and started > until:
                    continue

                records.append(rec)

        # 最新的在前
        records.sort(key=lambda r: r.get("started_at", ""), reverse=True)
        return records[:limit]

    def stats(self, limit: int = 50) -> dict[str, Any]:
        """累计统计：最近 N 次run 的 token / 费用 / 成功率。"""
        records = self.query(limit=limit)
        if not records:
            return {
                "run_count": 0,
                "total_cost": 0.0,
                "total_tokens": 0,
                "total_llm_calls": 0,
                "success_count": 0,
                "failed_count": 0,
                "aborted_count": 0,
                "recent_runs": [],
            }

        total_cost = sum(r.get("cost", 0) for r in records)
        total_tokens = sum(r.get("total_tokens", 0) for r in records)
        total_calls = sum(r.get("llm_calls", 0) for r in records)
        success = sum(1 for r in records if r.get("success"))
        failed = sum(1 for r in records if not r.get("success"))
        aborted = sum(1 for r in records if r.get("aborted_reason"))

        return {
            "run_count": len(records),
            "total_cost": round(total_cost, 6),
            "total_tokens": total_tokens,
            "total_llm_calls": total_calls,
            "success_count": success,
            "failed_count": failed,
            "aborted_count": aborted,
            "avg_cost": round(total_cost / len(records), 6) if records else 0.0,
            "avg_tokens": total_tokens // len(records) if records else 0,
            "recent_runs": records,
        }
