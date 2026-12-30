"""字幕优化模块

使用LLM优化字幕内容，支持agent loop自动验证和修正。
"""

import weakref
import difflib
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import json_repair

from ..agent_loop import BaseAgentLoop
from ..asr.asr_data import ASRData, ASRDataSeg
from ..constants import (
    MAX_AGENT_STEPS,
    SIMILARITY_THRESHOLD_LONG,
    SIMILARITY_THRESHOLD_SHORT,
    SHORT_TEXT_WORD_LIMIT,
    TEMPERATURE_OPTIMIZE,
)
from ..entities import SubtitleProcessData
from ..llm import call_llm
from ..prompts import get_prompt
from ..split.alignment import SubtitleAligner
from ..utils.json_utils import extract_json
from ..utils.logger import setup_logger
from ..utils.text_utils import count_words

logger = setup_logger("subtitle_optimizer")


def _shutdown_executor_quietly(executor):
    """终结器回调：实例被回收或进程退出时释放线程池（shutdown 幂等）。"""
    try:
        executor.shutdown(wait=False)
    except Exception:
        pass


class _OptimizerAgentLoop(BaseAgentLoop[Dict[str, str], Dict[str, str]]):
    """优化专用 Agent Loop：继承统一基类"""

    def __init__(
        self,
        model: str,
        subtitle_chunk: Dict[str, str],
        custom_prompt: str,
        temperature: float = TEMPERATURE_OPTIMIZE,
    ):
        super().__init__(model=model, max_steps=MAX_AGENT_STEPS, temperature=temperature)
        self.subtitle_chunk = subtitle_chunk
        self.custom_prompt = custom_prompt

    def build_messages(self, input_data: Dict[str, str]) -> List[Dict[str, str]]:
        user_prompt = (
            f"Correct the following subtitles. Keep the original language, do not translate:\n"
            f"<input_subtitle>{str(self.subtitle_chunk)}</input_subtitle>"
        )

        if self.custom_prompt:
            user_prompt += (
                f"\nReference content:\n<reference>{self.custom_prompt}</reference>"
            )

        return [
            {"role": "system", "content": get_prompt("optimize/subtitle")},
            {"role": "user", "content": user_prompt},
        ]

    def parse_response(self, response_text: str) -> Dict[str, str]:
        return extract_json(response_text)

    def validate(self, input_data: Dict[str, str], response: Any) -> Tuple[bool, str]:
        # 复用外部验证逻辑（通过闭包传入原始chunk）
        return self._validate_response(response)

    def _validate_response(self, response: Any) -> Tuple[bool, str]:
        if not isinstance(response, dict):
            return (
                False,
                f"LLM返回结果类型Error，期望dict，实际{type(response)}",
            )

        expected_keys = set(self.subtitle_chunk.keys())
        actual_keys = set(response.keys())

        if expected_keys != actual_keys:
            missing = expected_keys - actual_keys
            extra = actual_keys - expected_keys

            error_parts = []
            if missing:
                error_parts.append(f"Missing keys: {sorted(missing)}")
            if extra:
                error_parts.append(f"Extra keys: {sorted(extra)}")

            error_msg = (
                "\n".join(error_parts) + f"\nRequired keys: {sorted(expected_keys)}\n"
                f"Please return the COMPLETE optimized dictionary with ALL {len(expected_keys)} keys."
            )
            return False, error_msg

        # 检查改动是否过大（逐条比较相似度）
        excessive_changes = []
        for key in expected_keys:
            original_text = self.subtitle_chunk[key]
            optimized_text = response[key]

            # 清理文本用于比较
            original_cleaned = re.sub(r"\s+", " ", original_text).strip()
            optimized_cleaned = re.sub(r"\s+", " ", optimized_text).strip()

            # 计算相似度
            matcher = difflib.SequenceMatcher(None, original_cleaned, optimized_cleaned)
            similarity = matcher.ratio()
            similarity_threshold = (
                SIMILARITY_THRESHOLD_SHORT
                if count_words(original_text) <= SHORT_TEXT_WORD_LIMIT
                else SIMILARITY_THRESHOLD_LONG
            )

            # 相似度过低
            if similarity < similarity_threshold:
                excessive_changes.append(
                    f"Key '{key}': similarity {similarity:.1%} < {similarity_threshold:.0%}. "
                    f"Original: '{original_text}' → Optimized: '{optimized_text}' "
                )

        if excessive_changes:
            error_msg = ";\n".join(excessive_changes)
            error_msg += (
                "\n\nYour optimizations changed the text too much. "
                "Keep high similarity (≥70% for normal text) by making MINIMAL changes: "
                "only fix recognition errors and improve clarity, "
                "but preserve the original wording, length and structure as much as possible."
            )
            return False, error_msg

        return True, ""


class SubtitleOptimizer:
    """字幕优化器

    使用LLM优化字幕内容，支持:
    - Agent loop自动验证和修正
    - 并发批量处理
    - 自动对齐修复
    """

    def __init__(
        self,
        thread_num: int,
        batch_num: int,
        model: str,
        custom_prompt: str,
        update_callback: Optional[Callable] = None,
    ):
        """初始化优化器

        Args:
            thread_num: 并发线程数
            batch_num: 每批处理的字幕数量
            model: LLM模型名称
            custom_prompt: 自定义优化提示词
            update_callback: 进度更新回调函数
        """
        self.thread_num = thread_num
        self.batch_num = batch_num
        self.model = model
        self.custom_prompt = custom_prompt
        self.update_callback = update_callback

        self.is_running = True
        self.executor: Optional[ThreadPoolExecutor] = None
        # 校正失败的批次数（失败批次保留原文）。必须让调用方能读到,
        # 否则"全部批次失败"和"真的校正完成"在界面上长得一模一样
        self.failed_chunks = 0
        self._init_thread_pool()

    def _init_thread_pool(self) -> None:
        """初始化线程池并注册清理函数"""
        self.executor = ThreadPoolExecutor(max_workers=self.thread_num)
        weakref.finalize(self, _shutdown_executor_quietly, self.executor)

    def optimize_subtitle(self, subtitle_data: Union[str, ASRData]) -> ASRData:
        """优化字幕

        Args:
            subtitle_data: 字幕文件路径或ASRData对象

        Returns:
            优化后的ASRData对象
        """
        try:
            # Reading字幕
            if isinstance(subtitle_data, str):
                asr_data = ASRData.from_subtitle_file(subtitle_data)
            else:
                asr_data = subtitle_data

            # 转换为字典格式
            subtitle_dict = {
                str(i): seg.text for i, seg in enumerate(asr_data.segments, 1)
            }

            # 分批处理
            chunks = self._split_chunks(subtitle_dict)

            # 并行优化
            optimized_dict = self._parallel_optimize(chunks)

            # 创建新segments
            new_segments = self._create_segments(asr_data.segments, optimized_dict)

            return ASRData(new_segments)

        except Exception as e:
            logger.error(f"Optimization failed: {str(e)}")
            raise RuntimeError(f"Optimization failed: {str(e)}")

    def _split_chunks(self, subtitle_dict: Dict[str, str]) -> List[Dict[str, str]]:
        """将字幕字典分割成批次

        Args:
            subtitle_dict: 字幕字典 {index: text}

        Returns:
            批次列表
        """
        items = list(subtitle_dict.items())
        return [
            dict(items[i : i + self.batch_num])
            for i in range(0, len(items), self.batch_num)
        ]

    def _parallel_optimize(self, chunks: List[Dict[str, str]]) -> Dict[str, str]:
        """并行优化All批次

        Args:
            chunks: 字幕批次列表

        Returns:
            优化后的字幕字典
        """
        if not self.executor:
            raise ValueError("Thread pool not initialized")

        optimized_dict: Dict[str, str] = {}
        self.failed_chunks = 0

        def _run_batch(batch_list: List[Dict[str, str]]) -> List[Dict[str, str]]:
            """提交并收集一批，返回仍失败的 chunk（未写入 optimized_dict）"""
            batch_futures = [
                (self.executor.submit(self._optimize_chunk, chunk), chunk)
                for chunk in batch_list
            ]
            failed = []
            for future, chunk in batch_futures:
                if not self.is_running:
                    # 用户中止：明确报错，避免静默产出缺块的结果
                    raise InterruptedError(
                        f"字幕优化已中止：{len(batch_futures)} 批中尚有未完成部分"
                    )
                try:
                    result = future.result()
                    if result is chunk:
                        # _optimize_chunk 失败时原样返回本 chunk（对象同一性判定）
                        failed.append(chunk)
                    else:
                        optimized_dict.update(result)
                except Exception as e:
                    logger.error(f"Optimization batch failed: {str(e)}")
                    failed.append(chunk)
            return failed

        failed = _run_batch(chunks)

        # 免费服务拥挤/网络抖动导致的失败批次自动重试一轮。
        # 失败结果不写缓存，重试是真请求；重试仍失败才保留原文。
        if failed:
            logger.warning(
                f"{len(failed)}/{len(chunks)} 批校正失败（网络抖动或服务拥挤），自动重试一轮..."
            )
            failed = _run_batch(failed)

        self.failed_chunks = len(failed)
        for chunk in failed:
            optimized_dict.update(chunk)  # 重试仍失败，保留原文

        return optimized_dict

    def _optimize_chunk(self, subtitle_chunk: Dict[str, str]) -> Dict[str, str]:
        """优化单个字幕批次

        Args:
            subtitle_chunk: 字幕批次字典

        Returns:
            优化后的字幕批次
        """
        start_idx = next(iter(subtitle_chunk))
        end_idx = next(reversed(subtitle_chunk))
        logger.debug(f"[+]Optimizing subtitles: {start_idx} - {end_idx}")

        try:
            agent = _OptimizerAgentLoop(
                model=self.model,
                subtitle_chunk=subtitle_chunk,
                custom_prompt=self.custom_prompt,
                temperature=TEMPERATURE_OPTIMIZE,
            )
            result = agent.run(subtitle_chunk)

            # Agent Loop 基类不内置对齐修复: 校验通过时键一一对应, 但达到
            # 最大重试轮次的兜底结果可能存在段落合并/拆分（键不匹配），
            # 需对齐回原索引，否则这些行会被静默丢弃
            if isinstance(result, dict):
                result = self._repair_subtitle(subtitle_chunk, result)
                if set(result.keys()) != set(subtitle_chunk.keys()):
                    # 对齐后行数仍不一致，按失败处理保留原文（计入失败批次重试）
                    return subtitle_chunk
            else:
                return subtitle_chunk

            if self.update_callback:
                callback_data = [
                    SubtitleProcessData(
                        index=int(idx),
                        original_text=subtitle_chunk[idx],
                        optimized_text=result[idx],
                    )
                    for idx in sorted(result.keys(), key=int)
                ]
                self.update_callback(callback_data)

            return result

        except Exception as e:
            logger.error(f"Optimization failed: {str(e)}")
            # 本批校正失败, 保留原文。失败计数由 _parallel_optimize 统一判定
            # （含自动重试轮），此处不重复计数
            return subtitle_chunk

    @staticmethod
    def _repair_subtitle(
        original: Dict[str, str], optimized: Dict[str, str]
    ) -> Dict[str, str]:
        """修复字幕对齐

        使用SubtitleAligner对齐原文和优化后的文本，
        处理优化过程中可能产生的段落合并或拆分。

        Args:
            original: 原始字幕字典
            optimized: 优化后字幕字典

        Returns:
            对齐后的字幕字典
        """
        try:
            aligner = SubtitleAligner()
            original_list = list(original.values())
            optimized_list = list(optimized.values())

            aligned_source, aligned_target = aligner.align_texts(
                original_list, optimized_list
            )

            if len(aligned_source) != len(aligned_target):
                logger.warning("Alignment length mismatch，returning original")
                return optimized

            # 重建字典，保持原有索引
            start_id = next(iter(original.keys()))
            return {
                str(int(start_id) + i): text for i, text in enumerate(aligned_target)
            }

        except Exception as e:
            logger.error(f"Alignment failed: {str(e)}，returning original")
            return optimized

    @staticmethod
    def _create_segments(
        original_segments: List[ASRDataSeg],
        optimized_dict: Dict[str, str],
    ) -> List[ASRDataSeg]:
        """从优化字典创建新的ASRDataSeg列表

        Args:
            original_segments: 原始Subtitle segment列表
            optimized_dict: 优化后字幕字典

        Returns:
            新的Subtitle segment列表
        """
        return [
            ASRDataSeg(
                text=optimized_dict.get(str(i), seg.text),
                start_time=seg.start_time,
                end_time=seg.end_time,
            )
            for i, seg in enumerate(original_segments, 1)
        ]

    def stop(self) -> None:
        """停止优化器并清理资源"""
        if not self.is_running:
            return

        self.is_running = False

        if self.executor:
            try:
                self.executor.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass
            finally:
                self.executor = None
