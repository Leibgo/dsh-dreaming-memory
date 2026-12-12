"""重要性打分：type → 默认 importance 查表 + 纠错信号加权。

不让 scorer 自由决定权重，避免不可测。
纠错信号："不要/别/记住/以后/记住不要" 等显式指令，命中加 0.1。
"""

from __future__ import annotations

import re

# type → 默认 importance
DEFAULT_IMPORTANCE: dict[str, float] = {
    "user_preference": 0.8,
    "project_convention": 0.8,
    "important_decision": 0.9,
    "long_term_goal": 0.9,
    "todo": 0.6,
    "fact": 0.5,
}

# 纠错/强指令信号
CORRECTION_SIGNALS: list[re.Pattern[str]] = [
    re.compile(r"不要|别|禁止|记住|以后|务必|一定|切勿|不准", re.IGNORECASE),
    re.compile(r"don'?t|never|always|remember|must|forbidden", re.IGNORECASE),
]

CORRECTION_BOOST = 0.1


def score(type_: str, content: str, confidence: float = 1.0) -> float:
    """计算 importance：默认值 + 纠错信号加权，clamp 到 [0, 1]。"""
    base = DEFAULT_IMPORTANCE.get(type_, 0.5)
    boost = CORRECTION_BOOST if any(p.search(content) for p in CORRECTION_SIGNALS) else 0.0
    # confidence 影响：低置信度适度降权
    val = base + boost - (1.0 - confidence) * 0.1
    return max(0.0, min(1.0, val))
