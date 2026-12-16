"""运行安全测试：中断信号、预算熔断、审计日志、费用统计。

覆盖四个功能：
1. 中断按钮：InterruptSignal 文件信号，pipeline 批次边界检查后停止，已完成批次推进 cursor。
2. 审计日志：每次 run 写 audit.jsonl，含 token/费用/耗时/状态，可按状态过滤查询。
3. 费用统计：从 LLM usage 累计 token，按单价算费用，RunResult 暴露。
4. 熔断机制：budget_limit / max_requests_per_run 超阈值即中断，已完成批次推进 cursor。
"""

from __future__ import annotations

import json
from pathlib import Path

from adapters.protocol import ChatLogAdapter, Message, SessionRef
from core.audit import AuditLogger
from core.budget import BudgetConfig, BudgetTracker
from core.extractor import Extractor, MockLLMClient
from core.interrupt import InterruptSignal
from core.pipeline import DreamingPipeline
from core.writer import MemoryWriter


class FakeAdapter(ChatLogAdapter):
    """记录 cursor 推进，用于验证中断后 cursor 是否保留。"""

    def __init__(self, sessions: dict[str, list[Message]]):
        self.sessions = sessions
        self.cursors: dict[str, str | None] = {sid: None for sid in sessions}
        self.cursor_history: list[str] = []

    def list_sessions(self) -> list[SessionRef]:
        return [SessionRef(id=sid) for sid in self.sessions]

    def read_messages(self, session: SessionRef, since_cursor: str | None) -> list[Message]:
        msgs = self.sessions.get(session.id, [])
        if since_cursor is None:
            return list(msgs)
        cursor_seq = int(since_cursor) if since_cursor.isdigit() else -1
        return [m for m in msgs if m.metadata.get("seq", 0) > cursor_seq]

    def get_cursor(self, session: SessionRef) -> str | None:
        return self.cursors.get(session.id)

    def save_cursor(self, session: SessionRef, cursor: str) -> None:
        self.cursors[session.id] = cursor
        self.cursor_history.append(f"{session.id}:{cursor}")


def _msg(sid: str, mid: str, seq: int, role: str, content: str) -> Message:
    return Message(
        id=mid, session_id=sid, role=role, content=content,
        timestamp="2026-01-01T00:00:00", metadata={"seq": seq},
    )


def _msgs(sid: str, n: int) -> list[Message]:
    return [_msg(sid, f"m{i}", i, "user", f"消息 {i}，项目用 Python 3.11") for i in range(1, n + 1)]


# ========== 中断信号 ==========

def test_interrupt_signal_file(tmp_path):
    """InterruptSignal 写文件后 check 返回 True，clear 后 False。"""
    sig = InterruptSignal(tmp_path / ".interrupt")
    assert sig.check() is False

    sig.trigger(pid=12345)
    assert sig.check() is True
    assert sig.reason() == "12345"

    sig.clear()
    assert sig.check() is False


def test_pipeline_interrupt_stops_at_batch_boundary(tmp_path):
    """中断信号在批次边界触发：已完成批次保留并推进 cursor，后续未处理批次不推进。

    构造 3 个 session 各 1 条消息（batch_size=1，每个 session 一批）。
    第一个 session 处理完后写中断信号，第二个 session 不应处理。
    """
    sessions = {
        "s1": [_msg("s1", "m1", 1, "user", "用户喜欢用 tabs 缩进")],
        "s2": [_msg("s2", "m2", 1, "user", "项目用 Python 3.11")],
        "s3": [_msg("s3", "m3", 1, "user", "服务器 IP 10.0.0.1")],
    }
    adapter = FakeAdapter(sessions)
    response = '[{"type": "fact", "content": "测试记忆", "confidence": 0.8}]'

    # 用包装的 MockLLMClient，每次调用后写中断信号
    class InterruptingMock(MockLLMClient):
        def __init__(self):
            super().__init__(response)
            self.call_count = 0

        def complete(self, prompt):
            from core.llm_client import LLMResponse
            self.call_count += 1
            resp = LLMResponse(text=response, usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15})
            # 第一次调用后写中断信号
            if self.call_count == 1:
                sig.trigger()
            return resp

    sig = InterruptSignal(tmp_path / ".interrupt")
    ext = InterruptingMock()
    writer = MemoryWriter(str(tmp_path))
    pipe = DreamingPipeline(
        adapter, Extractor(ext, batch_size=1), writer,
        interrupt=sig,
        budget=BudgetTracker(BudgetConfig()),
        audit=AuditLogger(str(tmp_path)),
    )

    result = pipe.run()

    # 被中断
    assert result.aborted_reason is not None
    assert "interrupted" in result.aborted_reason
    # 只处理了 1 个 session（第一个 session 的第一批 LLM 调用后中断信号触发）
    assert result.sessions_read == 1
    # 第一个 session 的批次已完成：cursor 推进，后续 session 不受影响
    assert adapter.cursor_history == ["s1:1"]
    assert adapter.cursors["s1"] == "1"
    # s2/s3 的 cursor 没推进
    assert adapter.cursors["s2"] is None
    assert adapter.cursors["s3"] is None


def test_interrupt_preserves_written_memories(tmp_path):
    """中断后已写入的 memory 保留在 index.json。"""
    sessions = {
        "s1": [_msg("s1", "m1", 1, "user", "用户喜欢用 tabs 缩进")],
        "s2": [_msg("s2", "m2", 1, "user", "项目用 Python 3.11")],
    }
    adapter = FakeAdapter(sessions)
    response = '[{"type": "fact", "content": "测试记忆", "confidence": 0.8}]'

    class InterruptingMock(MockLLMClient):
        def __init__(self, sig):
            super().__init__(response)
            self.sig = sig
            self.called = False

        def complete(self, prompt):
            from core.llm_client import LLMResponse
            if self.called:
                self.sig.trigger()
            self.called = True
            return LLMResponse(text=response, usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15})

    sig = InterruptSignal(tmp_path / ".interrupt")
    ext = InterruptingMock(sig)
    writer = MemoryWriter(str(tmp_path))
    pipe = DreamingPipeline(
        adapter, Extractor(ext, batch_size=1), writer,
        interrupt=sig,
        budget=BudgetTracker(BudgetConfig()),
        audit=AuditLogger(str(tmp_path)),
    )

    result = pipe.run()

    # 中断后已写入的 memory 在 index.json 里
    with (tmp_path / "index.json").open() as f:
        arr = json.load(f)
    assert len(arr) >= 1
    assert any("测试记忆" in m["content"] for m in arr)


# ========== 预算熔断 ==========

def test_budget_tracker_records_usage():
    """BudgetTracker 累计 token 和费用。"""
    cfg = BudgetConfig(
        budget_limit=1.0,
        max_requests_per_run=10,
        input_price_per_1m=1.0,
        output_price_per_1m=2.0,
    )
    tracker = BudgetTracker(cfg)
    tracker.record_usage({"prompt_tokens": 500_000, "completion_tokens": 250_000, "total_tokens": 750_000})

    assert tracker.prompt_tokens == 500_000
    assert tracker.completion_tokens == 250_000
    assert tracker.total_tokens == 750_000
    assert tracker.request_count == 1
    # 费用 = 500000/1M * 1.0 + 250000/1M * 2.0 = 0.5 + 0.5 = 1.0
    assert abs(tracker.cost - 1.0) < 0.001


def test_budget_trips_on_cost_limit():
    """费用超限触发熔断。"""
    cfg = BudgetConfig(
        budget_limit=0.5,
        input_price_per_1m=1.0,
        output_price_per_1m=0.0,
    )
    tracker = BudgetTracker(cfg)
    # 500K token * 1.0/1M = 0.5，刚好等于 limit
    tracker.record_usage({"prompt_tokens": 500_000, "completion_tokens": 0, "total_tokens": 500_000})
    tripped, reason = tracker.check()
    assert tripped is True
    assert "budget_limit" in reason


def test_budget_trips_on_request_count():
    """请求次数超限触发熔断。"""
    cfg = BudgetConfig(max_requests_per_run=3)
    tracker = BudgetTracker(cfg)
    tracker.record_usage({"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2})
    tracker.record_usage({"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2})
    tracker.record_usage({"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2})
    tripped, reason = tracker.check()
    assert tripped is True
    assert "max_requests_per_run" in reason


def test_budget_not_tripped_under_limit():
    """未超限不触发。"""
    cfg = BudgetConfig(budget_limit=10.0, max_requests_per_run=100)
    tracker = BudgetTracker(cfg)
    tracker.record_usage({"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150})
    tripped, reason = tracker.check()
    assert tripped is False


def test_pipeline_budget_trips_mid_run(tmp_path):
    """pipeline 运行中预算熔断：已完成批次推进 cursor，保留已写入 memory。"""
    sessions = {
        "s1": _msgs("s1", 5),
        "s2": _msgs("s2", 5),
    }
    adapter = FakeAdapter(sessions)
    response = '[{"type": "fact", "content": "测试记忆", "confidence": 0.8}]'
    ext = Extractor(MockLLMClient(response), batch_size=5)

    # 设 max_requests_per_run=1：第一批后即熔断
    budget = BudgetTracker(BudgetConfig(max_requests_per_run=1))
    writer = MemoryWriter(str(tmp_path))
    pipe = DreamingPipeline(
        adapter, ext, writer,
        budget=budget,
        audit=AuditLogger(str(tmp_path)),
    )

    result = pipe.run()

    assert result.aborted_reason is not None
    assert "max_requests_per_run" in result.aborted_reason
    # 只处理了第一个 session 的第一批
    assert result.sessions_read == 1
    # 已完成的第一批推进 cursor 到这批最后一条消息，s2 cursor 没推进
    assert adapter.cursors["s1"] == "5"
    assert adapter.cursors["s2"] is None


def test_pipeline_budget_cursor_matches_last_committed_batch(tmp_path):
    """第 N 批写入的记忆，cursor 必须推进到该批最后一条消息，下一轮不重复处理。"""
    from core.llm_client import LLMResponse

    class CountingMock:
        def __init__(self):
            self.calls = 0

        def complete(self, prompt):
            self.calls += 1
            text = f'[{{"type": "fact", "content": "记忆 {self.calls}", "confidence": 0.8}}]'
            return LLMResponse(
                text=text,
                usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            )

    adapter = FakeAdapter({"s1": _msgs("s1", 6)})
    writer = MemoryWriter(str(tmp_path))
    pipe = DreamingPipeline(
        adapter,
        Extractor(CountingMock(), batch_size=2),
        writer,
        budget=BudgetTracker(BudgetConfig(max_requests_per_run=3)),
        audit=AuditLogger(str(tmp_path)),
    )
    result = pipe.run()

    assert result.batches_processed == 3
    assert result.aborted_reason is not None
    assert "max_requests_per_run" in result.aborted_reason
    # 第 3 批（m5,m6）已写入，cursor 必须到 6
    assert adapter.cursors["s1"] == "6"
    with (tmp_path / "index.json").open() as f:
        arr = json.load(f)
    assert any(m["source_refs"] == ["s1:m5", "s1:m6"] for m in arr)

    # 下一轮不再重复读取已提交的批次
    pip2 = DreamingPipeline(
        adapter,
        Extractor(CountingMock(), batch_size=2),
        writer,
        budget=BudgetTracker(BudgetConfig(max_requests_per_run=3)),
    )
    result2 = pip2.run()
    assert result2.messages_read == 0


# ========== 审计日志 ==========

def test_audit_logger_writes_record(tmp_path):
    """run 结束后审计日志写入 audit.jsonl。"""
    sessions = {"s1": [_msg("s1", "m1", 1, "user", "项目用 Python 3.11")]}
    adapter = FakeAdapter(sessions)
    response = '[{"type": "fact", "content": "项目用 Python 3.11", "confidence": 0.8}]'
    ext = Extractor(MockLLMClient(response))
    writer = MemoryWriter(str(tmp_path))
    pipe = DreamingPipeline(
        adapter, ext, writer,
        budget=BudgetTracker(BudgetConfig()),
        audit=AuditLogger(str(tmp_path)),
    )

    result = pipe.run()

    # audit.jsonl 存在且有内容
    audit_file = tmp_path / "audit.jsonl"
    assert audit_file.exists()
    lines = audit_file.read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec["success"] is True
    assert rec["sessions_read"] == 1
    assert rec["accepted"] == 1
    assert rec["llm_calls"] == 1
    assert rec["prompt_tokens"] == 10  # MockLLMClient 返回的假 usage
    assert rec["completion_tokens"] == 5
    assert rec["total_tokens"] == 15
    assert "started_at" in rec
    assert "finished_at" in rec
    assert "duration_seconds" in rec
    assert rec["aborted_reason"] is None


def test_audit_logger_records_aborted(tmp_path):
    """中断的 run 在审计日志里记录 aborted_reason。"""
    sessions = {
        "s1": [_msg("s1", "m1", 1, "user", "项目用 Python 3.11")],
        "s2": [_msg("s2", "m2", 1, "user", "项目用 Python 3.11")],
    }
    adapter = FakeAdapter(sessions)
    response = '[{"type": "fact", "content": "测试", "confidence": 0.8}]'

    class InterruptingMock(MockLLMClient):
        def __init__(self, sig):
            super().__init__(response)
            self.sig = sig
            self.called = False

        def complete(self, prompt):
            from core.llm_client import LLMResponse
            if self.called:
                self.sig.trigger()
            self.called = True
            return LLMResponse(text=response, usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15})

    sig = InterruptSignal(tmp_path / ".interrupt")
    ext = InterruptingMock(sig)
    writer = MemoryWriter(str(tmp_path))
    pipe = DreamingPipeline(
        adapter, Extractor(ext, batch_size=1), writer,
        interrupt=sig,
        budget=BudgetTracker(BudgetConfig()),
        audit=AuditLogger(str(tmp_path)),
    )

    result = pipe.run()

    audit_file = tmp_path / "audit.jsonl"
    rec = json.loads(audit_file.read_text(encoding="utf-8").strip())
    assert rec["success"] is False
    assert rec["aborted_reason"] is not None
    assert "interrupted" in rec["aborted_reason"]


def test_audit_query_by_status(tmp_path):
    """审计日志按状态过滤查询。"""
    logger = AuditLogger(str(tmp_path))

    # 写几条不同状态的记录
    rec1 = logger.create_record()
    logger.finalize_record(rec1, success=True, sessions_read=1)

    rec2 = logger.create_record()
    logger.finalize_record(rec2, success=False, aborted_reason="budget exceeded", sessions_read=2)

    rec3 = logger.create_record()
    logger.finalize_record(rec3, success=False, sessions_read=3, errors=["some error"])

    # 查全部
    all_recs = logger.query()
    assert len(all_recs) == 3

    # 查成功的
    success_recs = logger.query(status="success")
    assert len(success_recs) == 1
    assert success_recs[0]["sessions_read"] == 1

    # 查中断的
    aborted_recs = logger.query(status="aborted")
    assert len(aborted_recs) == 1
    assert aborted_recs[0]["aborted_reason"] == "budget exceeded"

    # 查失败的
    failed_recs = logger.query(status="failed")
    assert len(failed_recs) == 2


def test_audit_stats(tmp_path):
    """审计日志累计统计。"""
    logger = AuditLogger(str(tmp_path))

    rec1 = logger.create_record()
    logger.finalize_record(rec1, success=True, sessions_read=1, llm_calls=5, total_tokens=100, cost=0.01)

    rec2 = logger.create_record()
    logger.finalize_record(rec2, success=True, sessions_read=2, llm_calls=10, total_tokens=200, cost=0.02)

    stats = logger.stats()
    assert stats["run_count"] == 2
    assert stats["total_cost"] == 0.03
    assert stats["total_tokens"] == 300
    assert stats["total_llm_calls"] == 15
    assert stats["success_count"] == 2
    assert stats["failed_count"] == 0


# ========== 费用统计 ==========

def test_pipeline_collects_token_usage(tmp_path):
    """pipeline 从 LLM 响应累计 token usage 到 RunResult。"""
    sessions = {"s1": _msgs("s1", 10)}
    adapter = FakeAdapter(sessions)
    response = '[{"type": "fact", "content": "测试", "confidence": 0.8}]'
    ext = Extractor(MockLLMClient(response), batch_size=5)
    writer = MemoryWriter(str(tmp_path))
    pipe = DreamingPipeline(
        adapter, ext, writer,
        budget=BudgetTracker(BudgetConfig()),
        audit=AuditLogger(str(tmp_path)),
    )

    result = pipe.run()

    # 10 条消息 / batch_size=5 = 2 批 = 2 次 LLM 调用
    assert result.llm_calls == 2
    # MockLLMClient 每次返回 prompt_tokens=10, completion_tokens=5, total_tokens=15
    assert result.prompt_tokens == 20
    assert result.completion_tokens == 10
    assert result.total_tokens == 30


def test_pipeline_calculates_cost(tmp_path):
    """pipeline 按配置单价算费用。"""
    sessions = {"s1": [_msg("s1", "m1", 1, "user", "项目用 Python 3.11")]}
    adapter = FakeAdapter(sessions)
    response = '[{"type": "fact", "content": "测试", "confidence": 0.8}]'
    ext = Extractor(MockLLMClient(response))
    writer = MemoryWriter(str(tmp_path))

    # 输入 1 美元/1M，输出 2 美元/1M
    # MockLLMClient: prompt_tokens=10, completion_tokens=5
    # 费用 = 10/1M * 1.0 + 5/1M * 2.0 = 0.00001 + 0.00001 = 0.00002
    budget = BudgetTracker(BudgetConfig(
        input_price_per_1m=1.0,
        output_price_per_1m=2.0,
    ))
    pipe = DreamingPipeline(
        adapter, ext, writer,
        budget=budget,
        audit=AuditLogger(str(tmp_path)),
    )

    result = pipe.run()

    assert result.llm_calls == 1
    assert result.prompt_tokens == 10
    assert result.completion_tokens == 5
    expected_cost = 10 / 1_000_000 * 1.0 + 5 / 1_000_000 * 2.0
    assert abs(result.cost - expected_cost) < 1e-9


def test_pipeline_without_budget_still_tracks_tokens(tmp_path):
    """没配 budget 的 pipeline 也跟踪 token，但费用为 0。"""
    sessions = {"s1": [_msg("s1", "m1", 1, "user", "项目用 Python 3.11")]}
    adapter = FakeAdapter(sessions)
    response = '[{"type": "fact", "content": "测试", "confidence": 0.8}]'
    ext = Extractor(MockLLMClient(response))
    writer = MemoryWriter(str(tmp_path))
    # 不传 budget（默认 None）
    pipe = DreamingPipeline(adapter, ext, writer, audit=AuditLogger(str(tmp_path)))

    result = pipe.run()

    assert result.llm_calls == 1
    assert result.total_tokens == 15
    assert result.cost == 0.0


# ========== 集成：配置构建 ==========

def test_build_pipeline_includes_safety_components(tmp_path):
    """build_pipeline_from_dict 注入 interrupt/budget/audit。"""
    from core.config import build_pipeline_from_dict

    config = {
        "adapter": "deepseek_harness",
        "adapter_config": {"dsh_home": str(tmp_path / "dsh"), "state_dir": str(tmp_path / "state")},
        "store_path": str(tmp_path / "store"),
        "model": {"provider": "mock"},
        "extraction": {"batch_size": 5, "max_items_per_run": 50},
        "budget": {
            "budget_limit": 1.0,
            "max_requests_per_run": 100,
            "input_price_per_1m": 0.5,
            "output_price_per_1m": 1.0,
        },
    }
    pipe = build_pipeline_from_dict(config)

    assert pipe.interrupt is not None
    assert pipe.budget is not None
    assert pipe.audit is not None
    assert pipe.budget.config.budget_limit == 1.0
    assert pipe.budget.config.max_requests_per_run == 100
    assert pipe.budget.config.input_price_per_1m == 0.5
    assert pipe.budget.config.output_price_per_1m == 1.0
