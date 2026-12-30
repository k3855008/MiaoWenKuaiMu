"""翻译器基类"""

import weakref
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, List, Optional

from videocaptioner.core.asr.asr_data import ASRData, ASRDataSeg
from videocaptioner.core.entities import SubtitleProcessData
from videocaptioner.core.translate.types import TargetLanguage
from videocaptioner.core.utils.cache import generate_cache_key, get_translate_cache
from videocaptioner.core.utils.logger import setup_logger

logger = setup_logger("subtitle_translator")

# 请求超时拆分: (连接超时, 读取超时)。
# 连接 5s: 正常可用网络建立 TLS 连接 <2s, 5s 已容忍抖动/DNS 慢;
# 被墙地址是 SYN 黑洞, 多等也不会通 —— 且目标域名解析出多个 IP 时
# urllib3 会逐个地址尝试, 单一 20s 连接超时会叠加成 40s+(实测),
# 5s 叠加后最坏 ~11s 即给出明确失败反馈。
# 读取 20s+: 服务生成翻译响应所需时间, 与"连不连得上"无关。
CONNECT_TIMEOUT = 5


def _shutdown_executor_quietly(executor):
    """终结器回调：实例被回收或进程退出时释放线程池。

    用 weakref.finalize 代替 atexit.register(self.stop)：
    后者持有实例强引用，导致翻译器即使任务结束也永不释放。
    finalize 只持弱引用，实例可正常回收；回收时（或进程退出时）
    回调触发，线程池被关闭。executor.shutdown 幂等，与 stop() 重复调用安全。
    """
    try:
        executor.shutdown(wait=False)
    except Exception:
        pass


class BaseTranslator(ABC):
    """翻译器基类"""

    def __init__(
        self,
        thread_num: int,
        batch_num: int,
        target_language: TargetLanguage,
        update_callback: Optional[Callable],
    ):
        self.thread_num = thread_num
        self.batch_num = batch_num
        self.target_language = target_language
        self.is_running = True
        self.update_callback = update_callback
        self.executor = None
        self._cache = get_translate_cache()

        self._init_thread_pool()

    def _init_thread_pool(self):
        """初始化线程池"""
        self.executor = ThreadPoolExecutor(max_workers=self.thread_num)
        weakref.finalize(self, _shutdown_executor_quietly, self.executor)

    def translate_subtitle(self, subtitle_data: ASRData) -> ASRData:
        """翻译字幕文件"""
        try:
            asr_data = subtitle_data

            # 将ASRData转换为SubtitleProcessData列表
            translate_data_list = [
                SubtitleProcessData(index=i, original_text=seg.text)
                for i, seg in enumerate(asr_data.segments, 1)
            ]

            # 分批处理字幕
            chunks = self._split_chunks(translate_data_list)

            # 多线程翻译
            translated_list = self._parallel_translate(chunks)

            # 设置Subtitle segment的翻译文本
            new_segments = self._set_segments_translated_text(
                asr_data.segments, translated_list
            )

            return ASRData(new_segments)
        except Exception as e:
            logger.error(f"Translation failed: {str(e)}")
            raise RuntimeError(f"Translation failed: {str(e)}")

    def _split_chunks(
        self, translate_data_list: List[SubtitleProcessData]
    ) -> List[List[SubtitleProcessData]]:
        """将字幕分割成块"""
        return [
            translate_data_list[i : i + self.batch_num]
            for i in range(0, len(translate_data_list), self.batch_num)
        ]

    def _parallel_translate(
        self, chunks: List[List[SubtitleProcessData]]
    ) -> List[SubtitleProcessData]:
        """并行翻译All块"""
        translated_list = []
        total_segments = sum(len(c) for c in chunks)

        def _run_chunks(chunk_list):
            """提交并收集一批，返回仍失败的 chunk 列表（不写入 translated_list）"""
            fut_map = {
                self.executor.submit(self._safe_translate_chunk, c): c
                for c in chunk_list
            }
            failed = []
            for future in as_completed(fut_map):
                if not self.is_running:
                    # 用户中止：明确报错，绝不返回缺块的"成功"结果
                    raise InterruptedError(
                        f"翻译已中止：{len(fut_map)} 块中尚有未完成部分"
                    )
                try:
                    translated_list.extend(future.result())
                except Exception as e:
                    logger.error(f"Translation chunk failed: {e}")
                    failed.append(fut_map[future])
            return failed

        failed_chunks = _run_chunks(chunks)

        # 免费服务拥挤/网络抖动导致的失败块自动重试一轮。
        # 失败结果不写缓存，重试是真请求；重试仍失败才保留原文。
        if failed_chunks:
            logger.warning(
                f"{len(failed_chunks)}/{len(chunks)} 块翻译失败（网络抖动或服务拥挤），自动重试一轮..."
            )
            failed_chunks = _run_chunks(failed_chunks)

        # 重试仍失败：保留原文（计入失败率判定）
        for chunk in failed_chunks:
            translated_list.extend(chunk)
        failed_count = sum(len(c) for c in failed_chunks)

        # Raise if all or most translations failed
        if failed_count > 0 and total_segments > 0:
            fail_rate = failed_count / total_segments
            if fail_rate >= 0.5:
                raise RuntimeError(
                    f"Translation failed: {failed_count}/{total_segments} segments failed "
                    f"({fail_rate:.0%}). Check your API key and network connection."
                )
            elif failed_count > 0:
                logger.warning(f"Translation partially failed: {failed_count}/{total_segments} segments")

        return translated_list

    def _get_cache_key(self, chunk: List[SubtitleProcessData]) -> str:
        """生成缓存键"""
        class_name = self.__class__.__name__
        chunk_key = generate_cache_key(chunk)
        lang = self.target_language.value
        return f"{class_name}:{chunk_key}:{lang}"

    def _safe_translate_chunk(
        self, chunk: List[SubtitleProcessData]
    ) -> List[SubtitleProcessData]:
        """安全的翻译块"""
        try:
            cache_key = self._get_cache_key(chunk)
            try:
                cached_result = self._cache.get(cache_key, default=None)
            except Exception:
                # Graceful degradation: corrupted cache (e.g. old pickle from app→videocaptioner rename)
                cached_result = None
                self._cache.delete(cache_key)
            if cached_result is not None:
                return cached_result

            # 逐条上报标记: 降级路径(LLM 单条翻译)会在 _translate_chunk 内
            # 逐条回调进度, 整块回调再执行一次会把进度计成双倍
            self._itemwise_reported = False
            result = self._translate_chunk(chunk)

            # 部分免费翻译器（bing/google/deeplx）失败时只记日志、返回空译文。
            # 空译文不能写入缓存，否则 7 天内重跑都会命中缓存、永远拿到空翻译。
            if all((d.translated_text or "").strip() for d in result):
                self._cache.set(cache_key, result, expire=86400 * 7)
            else:
                logger.warning(
                    f"Chunk contains empty translations, skip caching "
                    f"({sum(1 for d in result if not (d.translated_text or '').strip())}/{len(result)} empty)"
                )

            if self.update_callback and not getattr(self, "_itemwise_reported", False):
                self.update_callback(result)

            return result

        except Exception as e:
            logger.exception(f"Translation failed: {str(e)}")
            raise

    @staticmethod
    def _set_segments_translated_text(
        original_segments: List[ASRDataSeg], translated_list: List[SubtitleProcessData]
    ) -> List[ASRDataSeg]:
        """设置Subtitle segment的翻译文本"""
        # 创建索引到翻译文本的映射
        translation_map = {data.index: data.translated_text for data in translated_list}

        for i, seg in enumerate(original_segments, 1):
            if i not in translation_map:
                logger.error(f"Subtitle segment {i} has no translation")
                continue
            seg.translated_text = translation_map[i]

        return original_segments

    @abstractmethod
    def _translate_chunk(
        self, subtitle_chunk: List[SubtitleProcessData]
    ) -> List[SubtitleProcessData]:
        """翻译字幕块"""
        pass

    def stop(self):
        """停止翻译器"""
        if not self.is_running:
            return

        self.is_running = False
        if hasattr(self, "executor") and self.executor is not None:
            try:
                self.executor.shutdown(wait=False, cancel_futures=True)
            except Exception as e:
                logger.error(f"Error closing thread pool: {str(e)}")
            finally:
                self.executor = None
