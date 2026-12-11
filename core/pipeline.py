"""Pipeline：串联整个记忆整理流程。

reader → redactor → extractor → scorer(在 extractor 内) → deduper → conflict → writer

一次 run 的完整流程：
  1. reader 增量读取所有 session 新消息
  2. redactor 输入层脱敏
  3. extractor 调模型抽取 memory（含打分）
  4. deduper 去重 + 冲突检测
  5. conflict 标记冲突
  6. writer 写 index.json + 渲染 memory.md（含输出层脱敏兜底）
  7. evaluator 过期/降权

返回 RunResult 统计。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

from adapters.protocol import ChatLogAdapter, Message
from core.extractor import Extractor
from core.reader import IncrementalReader
from core.redactor import redact_messages
from core.deduper import apply_dedup
from core.conflict import mark_conflicts
from core.writer import Memory, MemoryWriter
from core.evaluator import expire_and_decay

log = logging.getLogger(__name__)


@dataclass
class RunResult:
    """一次 pipeline run 的统计。"""

    sessions_read: int = 0
    messages_read: int = 0
    items_extracted: int = 0
    items_after_dedup: int = 0
    conflicts: int = 0
    accepted: int = 0
    rejected_redaction: int = 0
    expired: int = 0
    decayed: int = 0
    errors: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        return (
            f"sessions={self.sessions_read} msgs={self.messages_read} "
            f"extracted={self.items_extracted} deduped={self.items_after_dedup} "
            f"conflicts={self.conflicts} accepted={self.accepted} "
            f"rejected={self.rejected_redaction} expired={self.expired} "
            f"decayed={self.decayed}"
        )


class DreamingPipeline:
    """记忆整理 pipeline。

    持有 adapter（读取聊天）、extractor（调模型）、writer（写 store）。
    run() 执行一轮完整整理。
    """

    def __init__(
        self,
        adapter: ChatLogAdapter,
        extractor: Extractor,
        writer: MemoryWriter,
        redaction_patterns: list[str] | None = None,
    ):
        self.adapter = adapter
        self.reader = IncrementalReader(adapter)
        self.extractor = extractor
        self.writer = writer
        self.redaction_patterns = redaction_patterns

    def run(self) -> RunResult:
        """执行一轮增量整理。"""
        result = RunResult()

        # 1. 增量读取所有 session
        try:
            new_by_session = self.reader.read_all_sessions()
        except Exception as e:
            result.errors.append(f"reader: {e}")
            log.exception("reader failed")
            return result

        if not new_by_session:
            log.info("no new messages, nothing to do")
            return result

        # 2. 逐 session：脱敏 + 抽取
        all_new_memories: list[Memory] = []
        for session_id, messages in new_by_session.items():
            result.sessions_read += 1
            result.messages_read += len(messages)
            try:
                # 输入层脱敏
                clean = redact_messages(messages, self.redaction_patterns)
                # 抽取 + 打分
                memories = self.extractor.extract(clean)
                all_new_memories.extend(memories)
                result.items_extracted += len(memories)
            except Exception as e:
                result.errors.append(f"extract {session_id}: {e}")
                log.warning("extract failed for %s: %s", session_id, e)
                continue

        if not all_new_memories:
            log.info("no memories extracted")
            self._expire_decay(result)
            return result

        # 3. 去重 + 冲突检测（对已有库）
        existing_list = list(self.writer.load_index().values())
        to_write, conflicts = apply_dedup(all_new_memories, existing_list)
        result.items_after_dedup = len(to_write)
        result.conflicts = len(conflicts)

        # 4. 冲突标记
        existing_dict = self.writer.load_index()
        pending = mark_conflicts(conflicts, existing_dict)

        # 5. 写入（含输出层脱敏兜底）
        # 先写 pending（冲突条目），再写 to_write（新+合并）
        all_to_write = pending + to_write
        if all_to_write:
            accepted, rejected = self.writer.write(all_to_write)
            result.accepted = accepted
            result.rejected_redaction = rejected

        # 冲突中被 supersede 的旧条目需要写回
        if conflicts:
            self.writer.save_index(existing_dict)
            self.writer.render_markdown()

        # 6. 过期/降权
        self._expire_decay(result)

        log.info("pipeline run: %s", result)
        if result.errors:
            log.warning("errors: %s", result.errors)
        return result

    def _expire_decay(self, result: RunResult) -> None:
        """过期/降权扫描。"""
        try:
            memories = self.writer.load_index()
            changed = expire_and_decay(memories)
            if changed:
                result.expired = sum(1 for m in changed if m.status == "expired")
                result.decayed = sum(
                    1 for m in changed if m.status == "active" and m.importance < 1.0
                )
                self.writer.save_index(memories)
                self.writer.render_markdown()
        except Exception as e:
            result.errors.append(f"expire_decay: {e}")
            log.warning("expire_decay failed: %s", e)
