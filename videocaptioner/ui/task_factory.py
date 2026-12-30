import datetime
import os
import re
import subprocess
import threading
from pathlib import Path
from typing import Optional

from videocaptioner.config import MODEL_PATH
from videocaptioner.core.entities import (
    LANGUAGES,
    LLMServiceEnum,
    SubtitleConfig,
    SubtitleTask,
    SynthesisConfig,
    SynthesisTask,
    TranscribeConfig,
    TranscribeTask,
    TranscriptAndSubtitleTask,
)
from videocaptioner.ui.common.config import cfg

# GPU 检测结果缓存（进程级单例），避免每次建任务重复阻塞 UI 线程
_gpu_cache_lock = threading.Lock()
_gpu_cache: dict | None = None  # {"has_nvidia": bool, "gpu_names": list[str]}


def _get_gpu_names_via_nvidia_smi() -> list[str]:
    """通过 nvidia-smi 获取 GPU 名称列表（GPUtil 不可用时的兜底）。"""
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if result.returncode == 0 and result.stdout.strip():
            names = [line.strip() for line in result.stdout.strip().split("\n") if line.strip()]
            return names
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pass
    except Exception:
        pass
    return []


def _detect_nvidia_gpus() -> tuple[bool, list[str]]:
    """实际检测逻辑，提取供缓存复用。优先 GPUtil，失败回退 nvidia-smi。"""
    # 1. 尝试 GPUtil（延迟加载：GPUtil 导入连带 distutils/setuptools 约 0.23s）
    try:
        import GPUtil  # noqa: F401

        import videocaptioner as _vc

        _vc.patch_gputil_popen()  # 首次加载 GPUtil 前，补打 CREATE_NO_WINDOW 补丁

        gpus = GPUtil.getGPUs()
        names = [gpu.name for gpu in gpus]
        if names:
            return (True, names)
    except Exception as e:
        _fallback_logger().debug(f"GPUtil 检测失败，尝试 nvidia-smi: {e}")

    # 2. 回退 nvidia-smi
    names = _get_gpu_names_via_nvidia_smi()
    if names:
        return (True, names)

    # 3. 都失败
    _fallback_logger().warning("GPU 检测失败：GPUtil 未安装/异常，且 nvidia-smi 不可用")
    return (False, [])


def _resolve_faster_whisper_device() -> str:
    """解析实际运行设备: 选了 cuda 但本机没有 NVIDIA 显卡时自动回退 CPU。

    避免 xxl 在无 GPU 机器上运行时报 CUDA 初始化错误; 有 N 卡时
    原样返回用户选择。检测失败(GPUtil 缺失/异常)保持用户选择,
    交由转录层的报错兜底。结果进程级缓存，首次检测后复用。
    """
    device = str(cfg.faster_whisper_device.value or "cpu")
    if device != "cuda":
        return device

    global _gpu_cache
    with _gpu_cache_lock:
        if _gpu_cache is None:
            has_nvidia, gpu_names = _detect_nvidia_gpus()
            _gpu_cache = {"has_nvidia": has_nvidia, "gpu_names": gpu_names}
        has_nvidia = _gpu_cache["has_nvidia"]

    if not has_nvidia:
        _fallback_logger().warning(
            "本机未检测到 NVIDIA 显卡, 运行设备已从 cuda 自动回退为 cpu"
        )
        return "cpu"
    return "cuda"


def _fallback_logger():
    try:
        from videocaptioner.core.utils.logger import setup_logger

        return setup_logger("task_factory")
    except Exception:

        class _L:
            def warning(self, *a, **k):
                # 兼容 exc_info 参数，避免调用方传入时报错
                print("[task_factory]", *a)

        return _L()


class TaskFactory:
    """任务工厂类，用于创建各种类型的任务"""

    @staticmethod
    def get_ass_style(style_name: str) -> str:
        """获取 ASS 字幕样式内容 (via style_manager, JSON-first with .txt fallback)"""
        from videocaptioner.core.subtitle.style_manager import load_style

        style = load_style(style_name)
        if style is not None:
            return style.to_ass_string()
        return ""

    @staticmethod
    def get_rounded_style() -> dict:
        """获取圆角背景样式配置 (from UI cfg overrides)"""
        return {
            "font_name": cfg.rounded_bg_font_name.value,
            "font_size": cfg.rounded_bg_font_size.value,
            "bg_color": cfg.rounded_bg_color.value,
            "bg_opacity": cfg.rounded_bg_opacity.value,
            "text_color": cfg.rounded_bg_text_color.value,
            "translated_font_name": cfg.rounded_bg_translated_font_name.value,
            "translated_font_size": cfg.rounded_bg_translated_font_size.value,
            "translated_text_color": cfg.rounded_bg_translated_text_color.value,
            "translated_bg_color": cfg.rounded_bg_translated_bg_color.value,
            "translated_bg_opacity": cfg.rounded_bg_translated_bg_opacity.value,
            "dual_gap": cfg.rounded_bg_dual_gap.value,
            "bg_width_extra": cfg.rounded_bg_width_extra.value,
            "bg_height_extra": cfg.rounded_bg_height_extra.value,
            "corner_radius": cfg.rounded_bg_corner_radius.value,
            "padding_h": cfg.rounded_bg_padding_h.value,
            "padding_v": cfg.rounded_bg_padding_v.value,
            "margin_bottom": cfg.rounded_bg_margin_bottom.value,
            "line_spacing": cfg.rounded_bg_line_spacing.value,
            "letter_spacing": cfg.rounded_bg_letter_spacing.value,
        }

    @staticmethod
    def create_transcribe_task(
        file_path: str,
        need_next_task: bool = False,
        task_id: Optional[str] = None,
    ) -> TranscribeTask:
        """创建转录任务"""
        # 获取文件名
        file_name = Path(file_path).stem

        # 构建输出路径
        if need_next_task:
            need_word_time_stamp = cfg.need_split.value
            output_path = str(
                Path(cfg.work_dir.value)
                / file_name
                / "subtitle"
                / f"【原始字幕】{file_name}-{cfg.transcribe_model.value.value}-{cfg.transcribe_language.value.value}.srt"
            )
        else:
            need_word_time_stamp = False
            output_path = str(Path(file_path).parent / f"{file_name}.srt")

        # 程序目录经 TranscribeConfig.faster_whisper_bin_dir 显式传给转录层,
        # 由 FasterWhisperASR._resolve_program 按优先级解析, 不再依赖 PATH 注入
        bin_dir = str(cfg.faster_whisper_bin_dir.value or "").strip()

        config = TranscribeConfig(            transcribe_model=cfg.transcribe_model.value,
            transcribe_language=LANGUAGES[cfg.transcribe_language.value.value],
            need_word_time_stamp=need_word_time_stamp,
            output_format=cfg.transcribe_output_format.value,
            # Whisper Cpp 配置
            whisper_model=cfg.whisper_model.value,
            # Whisper API 配置
            whisper_api_key=cfg.whisper_api_key.value,
            whisper_api_base=cfg.whisper_api_base.value,
            whisper_api_model=cfg.whisper_api_model.value,
            whisper_api_prompt=cfg.whisper_api_prompt.value,
            # Faster Whisper 配置
            faster_whisper_program=cfg.faster_whisper_program.value,
            faster_whisper_bin_dir=bin_dir or None,
            faster_whisper_model=cfg.faster_whisper_model.value,
            faster_whisper_model_dir=str(
                cfg.faster_whisper_model_dir.value or MODEL_PATH
            ),
            faster_whisper_device=_resolve_faster_whisper_device(),
            faster_whisper_vad_filter=cfg.faster_whisper_vad_filter.value,
            faster_whisper_vad_threshold=cfg.faster_whisper_vad_threshold.value,
            faster_whisper_vad_method=cfg.faster_whisper_vad_method.value,
            faster_whisper_ff_mdx_kim2=cfg.faster_whisper_ff_mdx_kim2.value,
            faster_whisper_one_word=cfg.faster_whisper_one_word.value,
            faster_whisper_prompt=cfg.faster_whisper_prompt.value,
        )

        task = TranscribeTask(
            queued_at=datetime.datetime.now(),
            file_path=file_path,
            output_path=output_path,
            transcribe_config=config,
            need_next_task=need_next_task,
        )
        if task_id:
            task.task_id = task_id
        return task

    @staticmethod
    def create_subtitle_task(
        file_path: str,
        video_path: Optional[str] = None,
        need_next_task: bool = False,
        task_id: Optional[str] = None,
    ) -> SubtitleTask:
        """创建字幕任务"""
        output_name = (
            Path(file_path).stem.replace("【原始字幕】", "").replace("【下载字幕】", "")
        )
        # 只在需要翻译时添加翻译服务后缀
        suffix = (
            f"-{cfg.translator_service.value.value}" if cfg.need_translate.value else ""
        )

        if need_next_task:
            output_path = str(
                Path(file_path).parent / f"【样式字幕】{output_name}{suffix}.ass"
            )
        else:
            output_path = str(
                Path(file_path).parent / f"【字幕】{output_name}{suffix}.srt"
            )

        # 根据当前选择的LLM服务获取对应的配置
        current_service = cfg.llm_service.value
        if current_service == LLMServiceEnum.OPENAI:
            base_url = cfg.openai_api_base.value
            api_key = cfg.openai_api_key.value
            llm_model = cfg.openai_model.value
        elif current_service == LLMServiceEnum.SILICON_CLOUD:
            base_url = cfg.silicon_cloud_api_base.value
            api_key = cfg.silicon_cloud_api_key.value
            llm_model = cfg.silicon_cloud_model.value
        elif current_service == LLMServiceEnum.DEEPSEEK:
            base_url = cfg.deepseek_api_base.value
            api_key = cfg.deepseek_api_key.value
            llm_model = cfg.deepseek_model.value
        elif current_service == LLMServiceEnum.OLLAMA:
            base_url = cfg.ollama_api_base.value
            api_key = cfg.ollama_api_key.value
            llm_model = cfg.ollama_model.value
        elif current_service == LLMServiceEnum.LM_STUDIO:
            base_url = cfg.lm_studio_api_base.value
            api_key = cfg.lm_studio_api_key.value
            llm_model = cfg.lm_studio_model.value
        elif current_service == LLMServiceEnum.GEMINI:
            base_url = cfg.gemini_api_base.value
            api_key = cfg.gemini_api_key.value
            llm_model = cfg.gemini_model.value
        elif current_service == LLMServiceEnum.CHATGLM:
            base_url = cfg.chatglm_api_base.value
            api_key = cfg.chatglm_api_key.value
            llm_model = cfg.chatglm_model.value
        else:
            base_url = ""
            api_key = ""
            llm_model = ""

        config = SubtitleConfig(
            # 翻译配置
            base_url=base_url,
            api_key=api_key,
            llm_model=llm_model,
            deeplx_endpoint=cfg.deeplx_endpoint.value,
            bing_api_base=cfg.bing_api_base.value,
            bing_api_key=cfg.bing_api_key.value,
            bing_api_region=cfg.bing_api_region.value,
            baidu_app_id=cfg.baidu_app_id.value,
            baidu_secret_key=cfg.baidu_secret_key.value,
            tencent_secret_id=cfg.tencent_secret_id.value,
            tencent_secret_key=cfg.tencent_secret_key.value,
            # 翻译服务
            translator_service=cfg.translator_service.value,
            # 字幕处理
            need_reflect=cfg.need_reflect_translate.value,
            need_translate=cfg.need_translate.value,
            need_optimize=cfg.need_optimize.value,
            thread_num=cfg.thread_num.value,
            batch_size=cfg.batch_size.value,
            # 字幕布局、样式
            subtitle_layout=cfg.subtitle_layout.value,  # Now returns SubtitleLayoutEnum
            subtitle_style=TaskFactory.get_ass_style(cfg.subtitle_style_name.value),
            # 语义断句
            max_word_count_cjk=cfg.max_word_count_cjk.value,
            max_word_count_english=cfg.max_word_count_english.value,
            need_split=cfg.need_split.value,
            # 字幕翻译
            target_language=cfg.target_language.value,
            # 字幕提示
            custom_prompt_text=cfg.custom_prompt_text.value,
        )

        task = SubtitleTask(
            queued_at=datetime.datetime.now(),
            subtitle_path=file_path,
            video_path=video_path,
            output_path=output_path,
            subtitle_config=config,
            need_next_task=need_next_task,
        )
        if task_id:
            task.task_id = task_id
        return task

    @staticmethod
    def create_synthesis_task(
        video_path: str,
        subtitle_path: str,
        need_next_task: bool = False,
        task_id: Optional[str] = None,
    ) -> SynthesisTask:
        """创建视频合成任务"""
        # 输出文件名前缀可在「设置 → 保存配置」中自定义，留空则不加前缀。
        # 非法文件名字符会被剔除，避免用户填了 / : * 之类导致保存失败。
        prefix = re.sub(r'[\\/:*?"<>|\r\n\t]+', "", str(cfg.get(cfg.output_prefix) or "")).strip()
        stem = Path(video_path).stem
        file_name = f"【{prefix}】{stem}.mp4" if prefix else f"{stem}.mp4"
        output_path = str(Path(video_path).parent / file_name)
        # 前缀为空时输出路径会与源视频完全同名 —— ffmpeg 直接覆盖输入文件，
        # 原始视频永久丢失。此时强制加"合成"后缀避开源文件。
        if output_path == str(Path(video_path)):
            output_path = str(Path(video_path).parent / f"【合成】{stem}.mp4")

        # 只有启用样式时才传入样式配置
        use_style = cfg.use_subtitle_style.value
        config = SynthesisConfig(
            need_video=cfg.need_video.value,
            soft_subtitle=cfg.soft_subtitle.value,
            render_mode=cfg.subtitle_render_mode.value,
            video_quality=cfg.video_quality.value,
            subtitle_layout=cfg.subtitle_layout.value,
            ass_style=TaskFactory.get_ass_style(cfg.subtitle_style_name.value) if use_style else "",
            rounded_style=TaskFactory.get_rounded_style() if use_style else None,
        )

        task = SynthesisTask(
            queued_at=datetime.datetime.now(),
            video_path=video_path,
            subtitle_path=subtitle_path,
            output_path=output_path,
            synthesis_config=config,
            need_next_task=need_next_task,
        )
        if task_id:
            task.task_id = task_id
        return task

    @staticmethod
    def create_transcript_and_subtitle_task(
        file_path: str,
        output_path: Optional[str] = None,
        transcribe_config: Optional[TranscribeConfig] = None,
        subtitle_config: Optional[SubtitleConfig] = None,
    ) -> TranscriptAndSubtitleTask:
        """创建转录和字幕任务"""
        if output_path is None:
            output_path = str(
                Path(file_path).parent / f"{Path(file_path).stem}_processed.srt"
            )

        return TranscriptAndSubtitleTask(
            queued_at=datetime.datetime.now(),
            file_path=file_path,
            output_path=output_path,
            # 签名收了配置就必须带上，否则调用方传入的凭据/参数被静默丢弃，
            # 任务回落到 None 配置
            transcribe_config=transcribe_config,
            subtitle_config=subtitle_config,
        )
