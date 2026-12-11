"""scorer 测试：type 查表 + 纠错信号加权。"""

from __future__ import annotations

from core.scorer import score, DEFAULT_IMPORTANCE, CORRECTION_BOOST


def test_type_default():
    assert score("user_preference", "likes dark mode", 1.0) == DEFAULT_IMPORTANCE["user_preference"]


def test_correction_boost():
    base = score("user_preference", "likes dark mode", 1.0)
    boosted = score("user_preference", "记住不要用 tabs", 1.0)
    assert boosted == base + CORRECTION_BOOST


def test_low_confidence_penalty():
    high = score("fact", "some fact", 1.0)
    low = score("fact", "some fact", 0.2)
    assert low < high


def test_clamp_to_one():
    # important_decision 默认 0.9 + boost 0.1 = 1.0，confidence=1.0 不扣
    assert score("important_decision", "记住必须做 X", 1.0) == 1.0


def test_unknown_type_falls_back():
    assert score("unknown_type", "x", 1.0) == 0.5
