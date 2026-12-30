"""常量模块测试：验证 constants.py 中所有常量的取值合理性"""

import pytest

from videocaptioner.core.constants import (
    CJK_RATIO_THRESHOLD,
    MAX_AGENT_STEPS,
    SIMILARITY_THRESHOLD_LONG,
    SIMILARITY_THRESHOLD_SHORT,
    TEMPERATURE_OPTIMIZE,
    TEMPERATURE_RIVA,
    TEMPERATURE_SPLIT,
    TEMPERATURE_TRANSLATE_REFLECT,
    TEMPERATURE_TRANSLATE_SINGLE,
    TEMPERATURE_TRANSLATE_STANDARD,
)


class TestAgentLoopConstants:
    def test_max_agent_steps(self):
        """Agent Loop 最大步数应为 3"""
        assert MAX_AGENT_STEPS == 3


class TestTemperatureConstants:
    def test_temperatures_in_valid_range(self):
        """所有温度应在 [0, 2] 合法区间"""
        temps = [
            TEMPERATURE_TRANSLATE_STANDARD,
            TEMPERATURE_TRANSLATE_REFLECT,
            TEMPERATURE_TRANSLATE_SINGLE,
            TEMPERATURE_RIVA,
            TEMPERATURE_OPTIMIZE,
            TEMPERATURE_SPLIT,
        ]
        for t in temps:
            assert 0 <= t <= 2, f"温度越界: {t}"

    def test_standard_translate_low_temperature(self):
        """标准翻译温度应足够低以减少幻译（P0 修复: 原为 1.0）"""
        assert TEMPERATURE_TRANSLATE_STANDARD <= 0.5
        assert TEMPERATURE_TRANSLATE_SINGLE <= 0.5

    def test_reflect_higher_than_standard(self):
        """反思模式温度应高于标准模式（允许自我批判的多样性）"""
        assert TEMPERATURE_TRANSLATE_REFLECT > TEMPERATURE_TRANSLATE_STANDARD

    def test_split_deterministic(self):
        """断句温度应极低（要求确定性输出）"""
        assert TEMPERATURE_SPLIT <= 0.2


class TestSimilarityConstants:
    def test_short_threshold_lower_than_long(self):
        """短文本阈值应低于长文本（允许短句更大改动幅度）"""
        assert SIMILARITY_THRESHOLD_SHORT < SIMILARITY_THRESHOLD_LONG

    def test_thresholds_in_valid_range(self):
        for t in (SIMILARITY_THRESHOLD_SHORT, SIMILARITY_THRESHOLD_LONG):
            assert 0 < t < 1


class TestCjkRatio:
    def test_cjk_ratio_threshold(self):
        """中文译文 CJK 占比阈值应为 50%"""
        assert 0 < CJK_RATIO_THRESHOLD < 1
        assert CJK_RATIO_THRESHOLD == pytest.approx(0.5)