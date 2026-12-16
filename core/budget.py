"""预算熔断机制。

run 过程中实时累计 token 消耗和请求次数，超过任一阈值即中断。
已完成的批次会先推进 cursor，下一轮从断点继续。

配置项（budget 段）：
  budget_limit:       费用上限（货币单位，如美元）
  max_requests_per_run: 单次 run 的 LLM 请求次数上限
  input_price_per_1m:  输入 token 单价（每 100 万 token）
  output_price_per_1m: 输出 token 单价（每 100 万 token）
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class BudgetConfig:
    """预算熔断配置。"""

    budget_limit: float | None = None          # 费用上限，None 表示不限
    max_requests_per_run: int | None = None    # 请求次数上限，None 表示不限
    input_price_per_1m: float = 0.0            # 输入 token 单价 / 1M
    output_price_per_1m: float = 0.0           # 输出 token 单价 / 1M

    @classmethod
    def from_dict(cls, d: dict | None) -> "BudgetConfig":
        d = d or {}
        return cls(
            budget_limit=_opt_float(d.get("budget_limit")),
            max_requests_per_run=_opt_int(d.get("max_requests_per_run")),
            input_price_per_1m=float(d.get("input_price_per_1m", 0.0) or 0.0),
            output_price_per_1m=float(d.get("output_price_per_1m", 0.0) or 0.0),
        )


def _opt_float(v) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _opt_int(v) -> int | None:
    if v is None or v == "":
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


class BudgetTracker:
    """实时累计 token 用量 + 费用，检查是否超阈值。

    pipeline 每批调 record(prompt_tokens, completion_tokens) 累计，
    再调 check() 看是否触发熔断。
    """

    def __init__(self, config: BudgetConfig):
        self.config = config
        self.prompt_tokens: int = 0
        self.completion_tokens: int = 0
        self.total_tokens: int = 0
        self.request_count: int = 0
        self.cost: float = 0.0
        self.tripped_reason: str | None = None  # 触发熔断时的原因

    def record(self, prompt_tokens: int = 0, completion_tokens: int = 0, total_tokens: int = 0) -> None:
        """记录一次 LLM 调用的 token 用量。"""
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.total_tokens += total_tokens or (prompt_tokens + completion_tokens)
        self.request_count += 1
        self.cost = (
            self.prompt_tokens / 1_000_000 * self.config.input_price_per_1m
            + self.completion_tokens / 1_000_000 * self.config.output_price_per_1m
        )

    def record_usage(self, usage: dict) -> None:
        """从 OpenAI 兼容 usage dict 累计。"""
        pt = usage.get("prompt_tokens", 0) or 0
        ct = usage.get("completion_tokens", 0) or 0
        tt = usage.get("total_tokens", 0) or 0
        self.record(int(pt), int(ct), int(tt))

    def check(self) -> tuple[bool, str]:
        """检查是否触发熔断。返回 (tripped, reason)。

        触发后 tripped_reason 记录原因，pipeline 用它写审计日志。
        """
        if self.tripped_reason:
            return True, self.tripped_reason

        if self.config.budget_limit is not None and self.cost >= self.config.budget_limit:
            reason = (
                f"budget_limit exceeded: cost ${self.cost:.4f} >= "
                f"limit ${self.config.budget_limit:.4f}"
            )
            self.tripped_reason = reason
            return True, reason

        if (
            self.config.max_requests_per_run is not None
            and self.request_count >= self.config.max_requests_per_run
        ):
            reason = (
                f"max_requests_per_run exceeded: {self.request_count} >= "
                f"limit {self.config.max_requests_per_run}"
            )
            self.tripped_reason = reason
            return True, reason

        return False, ""

    @property
    def tripped(self) -> bool:
        return self.tripped_reason is not None
