"""音频分块 ASR 装饰器

为任何 BaseASR 实现添加音频分块转录能力，适用于长音频处理。
使用装饰器模式实现关注点分离。
"""

import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from pydub import AudioSegment

from ..utils.logger import setup_logger
from ..utils.progress_utils import ParallelProgressClamper
from .asr_data import ASRData
from .base import BaseASR
from .chunk_merger import ChunkMerger

logger = setup_logger("chunked_asr")

# 常量定义
MS_PER_SECOND = 1000
DEFAULT_CHUNK_LENGTH_SEC = 60 * 10  # 10 minutes
DEFAULT_CHUNK_OVERLAP_SEC = 10  # 10秒重叠
DEFAULT_CHUNK_CONCURRENCY = 3  # 3个并发


class ChunkedASR:
    """音频分块 ASR 包装器

    为任何 BaseASR 子类添加音频分块能力。
    适用于长音频的分块转录，避免 API 超时或内存溢出。

    工作流程:
        1. 将长音频切割为多个重叠的块
        2. 为每个块创建独立的 ASR 实例并发转录
        3. 使用 ChunkMerger 合并结果，消除重叠区域的重复内容

    示例:
        >>> # 使用 ASR 类和参数创建分块转录器
        >>> chunked_asr = ChunkedASR(
        ...     asr_class=BcutASR,
        ...     audio_path="long_audio.mp3",
        ...     asr_kwargs={"need_word_time_stamp": True},
        ...     chunk_length=1200
        ... )
        >>> result = chunked_asr.run(callback)

    Args:
        asr_class: ASR 类（非实例），如 BcutASR, JianYingASR
        audio_path: 音频文件路径
        asr_kwargs: 传递给 ASR 构造函数的参数字典
        chunk_length: 每块长度（秒），默认 480 秒（8分钟）
        chunk_overlap: 块之间重叠时长（秒），默认 10 秒
        chunk_concurrency: 并发转录数量，默认 3
    """

    def __init__(
        self,
        asr_class: type[BaseASR],
        audio_path: str,
        asr_kwargs: Optional[dict] = None,
        chunk_length: int = DEFAULT_CHUNK_LENGTH_SEC,
        chunk_overlap: int = DEFAULT_CHUNK_OVERLAP_SEC,
        chunk_concurrency: int = DEFAULT_CHUNK_CONCURRENCY,
    ):
        self.asr_class = asr_class
        self.audio_path = audio_path
        self.asr_kwargs = asr_kwargs or {}
        self.chunk_length_ms = chunk_length * MS_PER_SECOND
        self.chunk_overlap_ms = chunk_overlap * MS_PER_SECOND
        self.chunk_concurrency = chunk_concurrency

    def run(self, callback: Optional[Callable[[int, str], None]] = None) -> ASRData:
        """执行分块转录

        Args:
            callback: 进度回调函数(progress: int, message: str)

        Returns:
            ASRData: 合并后的转录结果
        """
        # 1. 分块音频
        chunks = self._split_audio()

        # 2. 如果只有一块，直接创建单个 ASR 实例转录
        if len(chunks) == 1:
            logger.debug("Audio shorter than chunk length, direct transcription")
            single_asr = self.asr_class(self.audio_path, **self.asr_kwargs)
            return single_asr.run(callback)

        logger.debug(f"Audio split into {len(chunks)}  chunks, starting parallel transcription")

        # 3. 并发转录All块
        chunk_results = self._transcribe_chunks(chunks, callback)

        # 4. 合并结果
        merged_result = self._merge_results(chunk_results, chunks)

        logger.debug(f"Chunk transcription complete, {len(merged_result.segments)}  segments")
        return merged_result

    def _split_audio(self) -> List[Tuple[int, int, int]]:
        """计算音频分块时间范围（不加载音频数据）

        Returns:
            List[(start_ms, end_ms, offset_ms), ...]
            每个元素包含：块起始时间、结束时间、全局时间偏移（毫秒）
        """
        # 仅加载一次音频以获取总时长
        audio = AudioSegment.from_file(self.audio_path)
        total_duration_ms = len(audio)

        logger.debug(
            f"音频总时长: {total_duration_ms/1000:.1f}s, "
            f"分块长度: {self.chunk_length_ms/1000:.1f}s, "
            f"重叠: {self.chunk_overlap_ms/1000:.1f}s"
        )

        chunks = []
        start_ms = 0

        while start_ms < total_duration_ms:
            end_ms = min(start_ms + self.chunk_length_ms, total_duration_ms)
            # offset_ms 即全局时间轴上的起始位置，用于合并时对齐
            chunks.append((start_ms, end_ms, start_ms))
            logger.debug(
                f"切割 chunk {len(chunks)}: "
                f"{start_ms/1000:.1f}s - {end_ms/1000:.1f}s"
            )

            # 下一个块的起始位置（有重叠）
            start_ms += self.chunk_length_ms - self.chunk_overlap_ms

            # 如果已到末尾，停止
            if end_ms >= total_duration_ms:
                break

        return chunks

    def _transcribe_chunks(
        self,
        chunks: List[Tuple[int, int, int]],
        callback: Optional[Callable[[int, str], None]],
    ) -> List[ASRData]:
        """并发转录多个音频块

        Args:
            chunks: 音频块列表 [(start_ms, end_ms, offset_ms), ...]
            callback: 进度回调

        Returns:
            List[ASRData]: 每个块的转录结果
        """
        results: List[Optional[ASRData]] = [None] * len(chunks)
        total_chunks = len(chunks)

        # 进度追踪: 使用 ParallelProgressClamper 聚合并钳制整体进度
        clamper = ParallelProgressClamper(total_chunks)

        def transcribe_single_chunk(
            idx: int, start_ms: int, end_ms: int, offset_ms: int
        ) -> Tuple[int, ASRData]:
            """转录单个音频块 - 从源文件切片导出临时文件"""
            logger.debug(f"Transcribing chunk {idx+1}/{total_chunks} (offset={offset_ms}ms)")

            def chunk_callback(progress: int, message: str):
                if not callback:
                    return
                overall = clamper.update_chunk(idx, progress)
                if overall is not None:
                    callback(overall, f"{idx+1}/{total_chunks}: {message}")

            # 从源文件加载并切片导出临时 mp3
            audio = AudioSegment.from_file(self.audio_path)
            chunk_audio = audio[start_ms:end_ms]
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
                chunk_audio.export(tmp.name, format="mp3")
                tmp_path = tmp.name

            try:
                # 为当前 chunk 创建独立的 ASR 实例，传入临时文件路径
                chunk_asr = self.asr_class(tmp_path, **self.asr_kwargs)

                # 调用 ASR 的 run() 方法转录
                asr_data = chunk_asr.run(chunk_callback)

                # 将结果时间轴偏移到全局时间轴
                for seg in asr_data.segments:
                    seg.start += offset_ms
                    seg.end += offset_ms

                logger.debug(
                    f"Chunk {idx+1}/{total_chunks} 转录完成，"
                    f"获得 {len(asr_data.segments)}  segments"
                )
                return idx, asr_data
            finally:
                Path(tmp_path).unlink(missing_ok=True)

        # 使用 ThreadPoolExecutor 并发转录
        with ThreadPoolExecutor(max_workers=self.chunk_concurrency) as executor:
            futures = {
                executor.submit(transcribe_single_chunk, i, start, end, offset): i
                for i, (start, end, offset) in enumerate(chunks)
            }

            for future in as_completed(futures):
                idx, asr_data = future.result()
                results[idx] = asr_data

        logger.debug(f"All {total_chunks}  chunks transcription complete")
        return [r for r in results if r is not None]  # 过滤 None

    def _merge_results(
        self, chunk_results: List[ASRData], chunks: List[Tuple[int, int, int]]
    ) -> ASRData:
        """使用 ChunkMerger 合并转录结果

        Args:
            chunk_results: 每个块的 ASRData 结果
            chunks: 原始音频块信息（用于获取 offset）

        Returns:
            合并后的 ASRData
        """
        merger = ChunkMerger(min_match_count=2, fuzzy_threshold=0.7)

        # 提取每个 chunk 的时间偏移（第3个元素 offset_ms）
        chunk_offsets = [offset for _, _, offset in chunks]

        # 合并
        merged = merger.merge_chunks(
            chunks=chunk_results,
            chunk_offsets=chunk_offsets,
            overlap_duration=self.chunk_overlap_ms,
        )
        return merged
