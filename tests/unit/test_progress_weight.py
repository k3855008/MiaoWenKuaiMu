"""进度权重测试：验证各任务类型的阶段权重配置

权重定义在 constants.py，由 batch_process_thread 消费。
"""

from videocaptioner.core.constants import (
    PROGRESS_WEIGHT_SUBTITLE_HALF,
    PROGRESS_WEIGHT_SUBTITLE_THIRD,
    PROGRESS_WEIGHT_SYNTHESIS_THIRD,
    PROGRESS_WEIGHT_TRANSCRIBE_HALF,
    PROGRESS_WEIGHT_TRANSCRIBE_THIRD,
)


class TestTransSubWeights:
    """转录+字幕（两阶段）权重"""

    def test_sum_to_full(self):
        total = PROGRESS_WEIGHT_TRANSCRIBE_HALF + PROGRESS_WEIGHT_SUBTITLE_HALF
        assert abs(total - 1.0) < 1e-9

    def test_transcribe_leaves_room(self):
        """转录阶段应给后续阶段留出进度空间"""
        assert 0 < PROGRESS_WEIGHT_TRANSCRIBE_HALF < 1


class TestFullProcessThirdWeights:
    """全流程三阶段各 1/3 权重"""

    def test_thirds_sum_to_full(self):
        total = (
            PROGRESS_WEIGHT_TRANSCRIBE_THIRD
            + PROGRESS_WEIGHT_SUBTITLE_THIRD
            + PROGRESS_WEIGHT_SYNTHESIS_THIRD
        )
        assert abs(total - 1.0) < 1e-9

    def test_thirds_are_equal(self):
        assert abs(PROGRESS_WEIGHT_TRANSCRIBE_THIRD - PROGRESS_WEIGHT_SUBTITLE_THIRD) < 1e-9
        assert abs(PROGRESS_WEIGHT_SUBTITLE_THIRD - PROGRESS_WEIGHT_SYNTHESIS_THIRD) < 1e-9