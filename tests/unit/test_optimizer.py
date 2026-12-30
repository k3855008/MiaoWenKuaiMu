"""字幕优化器测试：结果验证（键匹配/相似度阈值）、分批、对齐修复"""

import pytest

from videocaptioner.core.asr.asr_data import ASRData
from videocaptioner.core.optimize.optimize import _OptimizerAgentLoop, SubtitleOptimizer

SAMPLE_SRT = """1
00:00:00,000 --> 00:00:01,000
hello

2
00:00:01,000 --> 00:00:02,000
world
"""


def _make_loop(chunk, custom_prompt=""):
    return _OptimizerAgentLoop(
        model="fake",
        subtitle_chunk=chunk,
        custom_prompt=custom_prompt,
    )


class TestValidateOptimizationResult:
    def test_identical_text_valid(self):
        chunk = {"1": "今天天气不错"}
        loop = _make_loop(chunk)
        ok, err = loop.validate(chunk, {"1": "今天天气不错"})
        assert ok is True
        assert err == ""

    def test_key_mismatch_invalid(self):
        chunk = {"1": "a", "2": "b"}
        loop = _make_loop(chunk)
        ok, err = loop.validate(chunk, {"1": "a"})
        assert ok is False
        assert "Missing keys" in err

    def test_extra_keys_invalid(self):
        chunk = {"1": "a"}
        loop = _make_loop(chunk)
        ok, err = loop.validate(chunk, {"1": "a", "9": "x"})
        assert ok is False
        assert "Extra keys" in err

    def test_non_dict_invalid(self):
        chunk = {"1": "a"}
        loop = _make_loop(chunk)
        ok, err = loop.validate(chunk, ["not a dict"])
        assert ok is False

    def test_short_text_allows_larger_change(self):
        """短文本（≤10词）阈值 0.3：1 字以内的修正应通过"""
        chunk = {"1": "今天天气不错"}
        loop = _make_loop(chunk)
        # 6 字中改 2 字 → 相似度约 0.67 > 0.3 → 通过
        ok, _ = loop.validate(chunk, {"1": "今天天气很好"})
        assert ok is True

    def test_short_text_too_much_change_invalid(self):
        """短文本完全重写（相似度 ~0 < 0.3）→ 拒绝"""
        chunk = {"1": "你好"}
        loop = _make_loop(chunk)
        ok, err = loop.validate(chunk, {"1": "截然不同的内容"})
        assert ok is False
        assert "similarity" in err

    def test_long_text_strict_threshold(self):
        """长文本（>10词）完全重写（相似度 ~0 < 0.7）→ 拒绝"""
        original = "这段文字用来测试优化器相似度阈值的边界情况共计二十一个字以上"
        chunk = {"1": original}
        loop = _make_loop(chunk)
        ok, err = loop.validate(chunk, {"1": "完全无关的另一段全新内容与原文毫无关联"})
        assert ok is False
        assert "similarity" in err

    def test_long_text_identical_valid(self):
        original = "这段文字用来测试优化器相似度阈值的边界情况共计二十一个字以上"
        chunk = {"1": original}
        loop = _make_loop(chunk)
        ok, _ = loop.validate(chunk, {"1": original})
        assert ok is True


class TestSplitChunks:
    def test_split_by_batch_size(self):
        opt = SubtitleOptimizer(thread_num=1, batch_num=2, model="fake", custom_prompt="")
        try:
            chunks = opt._split_chunks({str(i): f"t{i}" for i in range(1, 6)})
            assert len(chunks) == 3  # 2 + 2 + 1
            assert list(chunks[0].keys()) == ["1", "2"]
            assert list(chunks[2].keys()) == ["5"]
        finally:
            opt.stop()

    def test_empty_input(self):
        opt = SubtitleOptimizer(thread_num=1, batch_num=2, model="fake", custom_prompt="")
        try:
            assert opt._split_chunks({}) == []
        finally:
            opt.stop()


class TestRepairSubtitle:
    def test_identical_maps_unchanged(self):
        original = {"1": "你好", "2": "世界"}
        result = SubtitleOptimizer._repair_subtitle(original, dict(original))
        assert result == {"1": "你好", "2": "世界"}

    def test_offset_start_id_preserved(self):
        """对齐后应按起始索引重建键"""
        original = {"5": "a", "6": "b"}
        result = SubtitleOptimizer._repair_subtitle(original, dict(original))
        assert list(result.keys()) == ["5", "6"]


class TestCreateSegments:
    def test_optimized_text_applied(self):
        asr_data = ASRData.from_srt(SAMPLE_SRT)
        segs = SubtitleOptimizer._create_segments(
            asr_data.segments, {"1": "你好", "2": "世界"}
        )
        assert [s.text for s in segs] == ["你好", "世界"]

    def test_missing_key_falls_back_to_original(self):
        asr_data = ASRData.from_srt(SAMPLE_SRT)
        segs = SubtitleOptimizer._create_segments(asr_data.segments, {"1": "你好"})
        assert segs[0].text == "你好"
        assert segs[1].text == "world"  # 缺失键保留原文


class TestStopIdempotent:
    def test_stop_twice_is_safe(self):
        opt = SubtitleOptimizer(thread_num=1, batch_num=2, model="fake", custom_prompt="")
        opt.stop()
        opt.stop()  # 第二次应静默返回（幂等）
        assert opt.executor is None