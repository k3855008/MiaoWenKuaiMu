from enum import Enum
from typing import Tuple


class ASRStatus(Enum):
    """ASR processing status with progress percentage.

    Each status contains a tuple of (message, progress_percentage).
    Progress ranges from 0 to 100.
    """

    # Initialization and file handling
    INITIALIZING = ("初始化", 0)
    CONVERTING_AUDIO = ("转换音频中", 5)

    # 人声分离阶段（仅 faster-whisper-xxl 开启人声分离时出现）
    SEPARATING = ("人声分离中", 5)
    # 41 而非 40：分离阶段 100% 已把进度推到区间顶点 40，事件若同为 40
    # 会被 UI 侧单调钳制吞掉不显示；取转录区间(40→95)起点后一格保证可见
    SEPARATED = ("人声分离完成", 41)

    # Upload phase (0-40%)
    UPLOADING = ("上传中", 10)
    UPLOAD_PART = ("分片上传中", 20)
    UPLOAD_COMMIT = ("提交上传", 30)
    UPLOAD_COMPLETE = ("上传完成", 40)

    # Task creation phase (40-60%)
    CREATING_TASK = ("创建任务中", 40)
    TASK_CREATED = ("任务已创建", 50)
    SUBMITTING = ("提交中", 50)

    # Processing phase (60-95%)
    TRANSCRIBING = ("转录中", 60)
    PROCESSING = ("处理中", 70)
    QUERYING_RESULT = ("查询结果中", 80)
    PARSING_RESULT = ("解析结果中", 90)

    # Completion phase (95-100%)
    FINALIZING = ("即将完成", 95)
    RECOGNIZED = ("语音识别完成", 95)
    COMPLETED = ("转录完成", 100)

    @property
    def message(self) -> str:
        """Get the status message."""
        return self.value[0]

    @property
    def progress(self) -> int:
        """Get the progress percentage (0-100)."""
        return self.value[1]

    def with_progress(self, progress: int) -> Tuple[int, str]:
        """Create a callback tuple with custom progress.

        Args:
            progress: Progress percentage (0-100)

        Returns:
            Tuple of (progress, message) suitable for callback functions
        """
        return (progress, self.message)

    def callback_tuple(self) -> Tuple[int, str]:
        """Get the callback tuple (progress, message)."""
        return (self.progress, self.message)
