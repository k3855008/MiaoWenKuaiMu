import os
from pathlib import Path
from typing import List

from PyQt5.QtCore import QThread, pyqtSignal

from videocaptioner.core.asr.asr_data import ASRData, ASRDataSeg
from videocaptioner.core.entities import (
    SubtitleConfig,
    SubtitleLayoutEnum,
    SubtitleProcessData,
    SubtitleRenderModeEnum,
    SubtitleTask,
    TranslatorServiceEnum,
)
from videocaptioner.core.llm.check_llm import check_llm_connection
from videocaptioner.core.llm.client import configure_llm
from videocaptioner.core.llm.context import (
    clear_task_context,
    generate_task_id,
    set_task_context,
    update_stage,
)
from videocaptioner.core.optimize.optimize import SubtitleOptimizer
from videocaptioner.core.split.split import SubtitleSplitter
from videocaptioner.core.translate.factory import TranslatorFactory
from videocaptioner.core.translate.types import TranslatorType, TargetLanguage, get_riva_lang_pair, is_riva_model
from videocaptioner.core.utils.logger import setup_logger
from videocaptioner.core.utils.worker_lifecycle import managed_workers
from videocaptioner.ui.common.config import cfg

SERVICE_TO_TYPE = {
    TranslatorServiceEnum.OPENAI: TranslatorType.OPENAI,
    TranslatorServiceEnum.GOOGLE: TranslatorType.GOOGLE,
    TranslatorServiceEnum.BING: TranslatorType.BING,
    TranslatorServiceEnum.DEEPLX: TranslatorType.DEEPLX,
    TranslatorServiceEnum.BAIDU: TranslatorType.BAIDU,
    TranslatorServiceEnum.TENCENT: TranslatorType.TENCENT,
}

logger = setup_logger("subtitle_optimization_thread")


def create_translator_from_config(
    config: SubtitleConfig,
    custom_prompt: str = "",
    callback=None,
):
    """根据 SubtitleConfig 创建翻译器"""
    translator_service = config.translator_service
    if translator_service not in SERVICE_TO_TYPE:
        raise ValueError(f"不支持的翻译服务: {translator_service}")

    if translator_service == TranslatorServiceEnum.DEEPLX:
        os.environ["DEEPLX_ENDPOINT"] = config.deeplx_endpoint or ""

    if translator_service == TranslatorServiceEnum.BING:
        return TranslatorFactory.create_translator(
            translator_type=TranslatorType.BING,
            thread_num=config.thread_num,
            batch_num=config.batch_size,
            target_language=config.target_language,
            update_callback=callback,
            bing_api_key=config.bing_api_key or "",
            bing_api_base=config.bing_api_base or "",
            bing_region=config.bing_api_region or "",
        )

    if translator_service == TranslatorServiceEnum.BAIDU:
        return TranslatorFactory.create_translator(
            translator_type=TranslatorType.BAIDU,
            thread_num=config.thread_num,
            batch_num=config.batch_size,
            target_language=config.target_language,
            update_callback=callback,
            baidu_app_id=config.baidu_app_id or "",
            baidu_secret_key=config.baidu_secret_key or "",
        )

    if translator_service == TranslatorServiceEnum.TENCENT:
        return TranslatorFactory.create_translator(
            translator_type=TranslatorType.TENCENT,
            thread_num=config.thread_num,
            batch_num=config.batch_size,
            target_language=config.target_language,
            update_callback=callback,
            tencent_secret_id=config.tencent_secret_id or "",
            tencent_secret_key=config.tencent_secret_key or "",
        )

    return TranslatorFactory.create_translator(
        translator_type=SERVICE_TO_TYPE[translator_service],
        thread_num=config.thread_num,
        batch_num=config.batch_size,
        target_language=config.target_language,
        model=config.llm_model or "",
        custom_prompt=custom_prompt,
        is_reflect=config.need_reflect,
        update_callback=callback,
    )


class SubtitleThread(QThread):
    finished = pyqtSignal(str, str)
    progress = pyqtSignal(int, str)
    update = pyqtSignal(dict)
    update_all = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, task: SubtitleTask):
        super().__init__()
        self.task: SubtitleTask = task
        self.subtitle_length = 0
        self.finished_subtitle_length = 0
        self.custom_prompt_text = ""
        self.splitter = None
        self.optimizer = None
        self.translator = None
        # 当前进度提示的阶段词("校正"/"翻译"/"处理"), 让百分比真实反映正在做的事
        self._stage_text = "处理"

    def set_custom_prompt_text(self, text: str):
        self.custom_prompt_text = text

    def _setup_llm_config(self) -> SubtitleConfig:
        """验证 LLM 配置并设置环境变量，返回 SubtitleConfig"""
        config = self.task.subtitle_config
        if not config:
            raise Exception(self.tr("LLM API 未配置, 请检查LLM配置"))
        if config.base_url and config.api_key and config.llm_model:
            success, message = check_llm_connection(
                config.base_url,
                config.api_key,
                config.llm_model,
            )
            if not success:
                raise Exception(f"{self.tr('LLM API 测试失败: ')}{message or ''}")
            configure_llm(config.base_url, config.api_key)
            return config
        else:
            raise Exception(self.tr("LLM API 未配置, 请检查LLM配置"))

    def run(self):
        try:
            # 设置任务上下文（必须在 try 内: path 异常时 error 信号才能触发,
            # 否则界面按钮永久禁用）
            task_file = (
                Path(self.task.video_path) if self.task.video_path else Path(self.task.subtitle_path)
            )
            set_task_context(
                task_id=self.task.task_id,
                file_name=task_file.name,
                stage="subtitle",
            )
            logger.info(f"\n{self.task.subtitle_config.print_config()}")

            # 字幕文件路径检查、对断句字幕路径进行定义
            subtitle_path = self.task.subtitle_path
            assert subtitle_path is not None, self.tr("字幕文件路径为空")

            subtitle_config = self.task.subtitle_config
            assert subtitle_config is not None, self.tr("字幕配置为空")

            asr_data = ASRData.from_subtitle_file(subtitle_path)

            # 1. 分割成字词级时间戳（对于非断句字幕且开启分割选项）
            if subtitle_config.need_split and not asr_data.is_word_timestamp():
                asr_data.split_to_word_segments()
                self.update_all.emit(asr_data.to_json())

            # 验证 LLM 配置
            if self.need_llm(subtitle_config, asr_data):
                self.progress.emit(2, self.tr("开始验证 LLM 配置..."))
                subtitle_config = self._setup_llm_config()

            # 2. 重新断句（对于字词级字幕）
            if asr_data.is_word_timestamp():
                update_stage("split")
                self.progress.emit(5, self.tr("语义断句中..."))
                logger.info("正在语义断句...")
                # 行宽自适应：按视频真实分辨率与样式字号/字距算出单行
                # 可容纳的字数，与设置取小 —— 竖屏自动收紧保证单行，
                # 横屏计算值大于设置值时不生效。拿不到视频/样式时不限制。
                max_cjk = subtitle_config.max_word_count_cjk
                max_en = subtitle_config.max_word_count_english
                video_path = self.task.video_path
                if video_path and Path(video_path).is_file():
                    try:
                        from videocaptioner.core.subtitle.ass_utils import (
                            calc_line_char_limits,
                        )

                        width, height = self._measure_resolution(video_path)
                        cjk_fit, en_fit = calc_line_char_limits(
                            width, height, subtitle_config.subtitle_style or ""
                        )
                        if cjk_fit > 0:
                            max_cjk = min(max_cjk, cjk_fit)
                        if en_fit > 0:
                            max_en = min(max_en, en_fit)
                        # 竖屏单独限制：手动值与宽度实测取小（手动更短时
                        # 用手动，手动超过一行容量时仍以宽度实测为准）
                        try:
                            portrait_limit = int(
                                cfg.get(cfg.max_word_count_cjk_portrait) or 0
                            )
                        except Exception:
                            portrait_limit = 0
                        if height > width and portrait_limit > 0:
                            max_cjk = min(max_cjk, portrait_limit)
                        logger.info(
                            "行宽自适应: 视频 %dx%d, 中文每段≤%d字, 英文每段≤%d词",
                            width, height, max_cjk, max_en,
                        )
                    except Exception as e:
                        logger.warning(f"行宽自适应计算失败, 按设置值断句: {e}")
                splitter = SubtitleSplitter(
                    thread_num=subtitle_config.thread_num,
                    model=subtitle_config.llm_model,
                    max_word_count_cjk=max_cjk,
                    max_word_count_english=max_en,
                )
                # 必须登记到实例上：SubtitleSplitter 内部持有
                # ThreadPoolExecutor(非守护线程)。旧实现用局部变量，
                # stop() 里清不到它 —— 每跑一次字幕就泄漏一批空闲线程，
                # 还会阻塞解释器退出导致"关窗后进程残留"。
                self.splitter = splitter
                with managed_workers(splitter):
                    asr_data = splitter.split_subtitle(asr_data)
                self.splitter = None
                self.update_all.emit(asr_data.to_json())

            # 2.5 硬换行兜底：LLM 断句偶发超宽（提示词约束不是硬约束），
            # 不开断句时原始段也可能远超单行宽度。用与合成一致的字体
            # 测量每行实际像素宽度，超宽行强制拆成多条并按宽度比例分配
            # 时间，保证渲染必然单行。拿不到视频/样式时跳过，不影响流程。
            asr_data = self._clamp_line_width(asr_data)
            self.update_all.emit(asr_data.to_json())

            # 3. 优化字幕
            context_info = f'The subtitles below are from a file named "{task_file}". Use this context to improve accuracy if needed.\n'
            custom_prompt = context_info + (subtitle_config.custom_prompt_text or "") + "\n"
            self.subtitle_length = len(asr_data.segments)

            if subtitle_config.need_optimize:
                update_stage("optimize")
                self.progress.emit(0, self.tr("字幕校正中..."))
                logger.info("正在字幕校正...")
                self.finished_subtitle_length = 0
                self._stage_text = "校正"
                if not subtitle_config.llm_model:
                    raise Exception(self.tr("LLM 模型未配置"))
                self.optimizer = SubtitleOptimizer(
                    thread_num=subtitle_config.thread_num,
                    batch_num=subtitle_config.batch_size,
                    model=subtitle_config.llm_model,
                    custom_prompt=custom_prompt or "",
                    update_callback=self.callback,
                )
                asr_data = self.optimizer.optimize_subtitle(asr_data)
                asr_data.remove_punctuation()
                self.update_all.emit(asr_data.to_json())
                # 校正阶段收尾提示：不再翻译时直接报完成；
                # 还要翻译时并入下一条翻译提示，避免单独一条一闪而过
                optimize_done = True
                optimize_failed = self.optimizer.failed_chunks
                if optimize_failed:
                    logger.warning(
                        "字幕校正有 %s 批失败(已保留原文), 常见原因: "
                        "当前 LLM 是翻译专用模型(如 Riva), 无法按格式返回校正 JSON",
                        optimize_failed,
                    )
            else:
                optimize_done = False
                optimize_failed = 0

            # 4. 翻译字幕
            if subtitle_config.need_translate:
                update_stage("translate")
                self.finished_subtitle_length = 0
                self._stage_text = "翻译"

                if not subtitle_config.target_language:
                    raise Exception(self.tr("目标语言未配置"))

                # 反思翻译只在通用 LLM 通道生效; Riva 专用翻译模型绕过反思
                # 逻辑, 提示里如实说明, 避免用户以为反思在起作用
                is_riva_model_flag = is_riva_model(subtitle_config.llm_model or "")
                done_prefix = self.tr("校正完成, ") if optimize_done else ""
                if optimize_failed:
                    done_prefix += self.tr("注意: {0} 批校正失败已保留原文, ").format(optimize_failed)
                if (
                    subtitle_config.need_reflect
                    and subtitle_config.translator_service == TranslatorServiceEnum.OPENAI
                    and not is_riva_model_flag
                ):
                    self.progress.emit(0, done_prefix + self.tr("翻译字幕中（反思模式开启，速度较慢）..."))
                else:
                    self.progress.emit(0, done_prefix + self.tr("翻译字幕中..."))
                logger.info("正在翻译字幕...")

                self.translator = create_translator_from_config(
                    subtitle_config, custom_prompt, self.callback
                )

                asr_data = self.translator.translate_subtitle(asr_data)

                # 移除末尾标点符号
                asr_data.remove_punctuation()
                self.update_all.emit(asr_data.to_json())

                # 保存翻译结果(单语、双语)
                if self.task.need_next_task and self.task.video_path:
                    for layout in SubtitleLayoutEnum:
                        save_path = str(
                            Path(self.task.subtitle_path).parent
                            / f"{Path(self.task.video_path).stem}-{layout.value}.srt"
                        )
                        asr_data.save(
                            save_path=save_path,
                            ass_style=subtitle_config.subtitle_style or "",
                            layout=layout,
                        )
                        logger.info(f"翻译字幕保存到：{save_path}")

            # 5. 保存字幕
            asr_data.save(
                save_path=self.task.output_path or "",
                ass_style=subtitle_config.subtitle_style or "",
                layout=subtitle_config.subtitle_layout or SubtitleLayoutEnum.ONLY_TRANSLATE,
            )
            logger.info(f"字幕保存到 {self.task.output_path}")

            # 6. 文件移动与清理
            if self.task.need_next_task and self.task.video_path:
                # 保存srt/ass文件到视频目录（对于全流程任务）
                save_srt_path = (
                    Path(self.task.video_path).parent / f"{Path(self.task.video_path).stem}.srt"
                )
                asr_data.to_srt(
                    save_path=str(save_srt_path),
                    layout=subtitle_config.subtitle_layout,
                )
                save_ass_path = (
                    Path(self.task.video_path).parent / f"{Path(self.task.video_path).stem}.ass"
                )
                asr_data.to_ass(
                    save_path=str(save_ass_path),
                    layout=subtitle_config.subtitle_layout,
                    style_str=subtitle_config.subtitle_style,
                )

            # 最终提示按实际做的事显示：只校正不翻译时明确说"字幕校正完成"，
            # 别用笼统的"处理完成"让用户猜刚才那步 LLM 到底干了什么；
            # 有失败批次时如实带出，防止"几秒完成"的假校正蒙混过关
            fail_suffix = (
                self.tr("（{0} 批校正失败, 已保留原文）").format(optimize_failed)
                if optimize_done and optimize_failed
                else ""
            )
            if optimize_done and not subtitle_config.need_translate:
                self.progress.emit(100, self.tr("字幕校正完成") + fail_suffix)
            else:
                self.progress.emit(100, self.tr("处理完成") + fail_suffix)
            logger.info("处理完成")
            self.finished.emit(self.task.video_path, self.task.output_path)

        except Exception as e:
            logger.exception(f"字幕处理失败: {str(e)}")
            self.error.emit(str(e))
            self.progress.emit(100, self.tr("字幕处理失败"))
        finally:
            # 无论成功还是失败，都要回收内部线程池，避免残留非守护线程
            self._shutdown_workers()
            clear_task_context()

    def _measure_resolution(self, video_path: str) -> tuple:
        """行宽测量用的显示分辨率（按所选预设方向校正）。

        手机竖拍视频常见"编码尺寸 1920x1080 + 旋转标记"：ffprobe 返回
        编码尺寸，竖屏会被误判成横屏，行宽上限与硬换行兜底全部失效。
        以预设自带方向为真值，方向与编码尺寸矛盾时交换宽高。
        """
        from videocaptioner.core.subtitle.ass_renderer import _get_video_resolution
        from videocaptioner.core.subtitle.style_manager import get_style_orientation

        width, height = _get_video_resolution(video_path)
        orientation = get_style_orientation(
            str(cfg.get(cfg.subtitle_style_name) or ""),
            mode=(
                "rounded"
                if cfg.get(cfg.subtitle_render_mode)
                == SubtitleRenderModeEnum.ROUNDED_BG
                else "ass"
            ),
        )
        if orientation == "竖屏" and width > height:
            width, height = height, width
        elif orientation == "横屏" and height > width:
            width, height = height, width
        return width, height

    def _clamp_line_width(self, asr_data: ASRData) -> ASRData:
        """超宽字幕强制拆行（与合成换行同口径测量），保证单行显示"""
        video_path = self.task.video_path
        style_str = self.task.subtitle_config.subtitle_style or ""
        if not video_path or not Path(video_path).is_file() or not style_str:
            return asr_data
        try:
            from videocaptioner.core.subtitle.ass_utils import style_line_metrics
            from videocaptioner.core.subtitle.text_utils import wrap_text

            width, height = self._measure_resolution(video_path)
            metrics = style_line_metrics(width, height, style_str)
        except Exception as e:
            logger.warning(f"硬换行兜底初始化失败, 跳过: {e}")
            return asr_data
        if metrics is None:
            return asr_data
        font, max_width, spacing = metrics

        new_segments = []
        clamped = 0
        for seg in asr_data.segments:
            text = (seg.text or "").strip()
            if not text:
                continue
            try:
                lines = wrap_text(text, font, max_width, spacing=spacing)
            except Exception:
                lines = [text]
            if len(lines) <= 1:
                new_segments.append(seg)
                continue
            clamped += 1
            # 按各行宽度比例分配时长，末行对齐原结束时间
            weights = [max(font.getlength(line), 1.0) for line in lines]
            total_w = sum(weights)
            dur = seg.end_time - seg.start_time
            start = seg.start_time
            for i, line in enumerate(lines):
                if i == len(lines) - 1:
                    end = seg.end_time
                else:
                    end = min(int(start + dur * weights[i] / total_w), seg.end_time)
                new_segments.append(
                    ASRDataSeg(text=line, start_time=int(start), end_time=int(end))
                )
                start = end
        if clamped:
            logger.info(f"硬换行兜底: {clamped} 条超宽字幕已强制拆行")
            return ASRData(new_segments)
        return asr_data

    def need_llm(self, subtitle_config: SubtitleConfig, asr_data: ASRData) -> bool:
        """判断当前任务是否需要 LLM 能力（用于决定是否预先校验 LLM 连接）。

        三个独立条件, 任一满足即需要 LLM:
        1. need_llm_optimize: 开启字幕校正（校正必须由 LLM 完成）
        2. need_llm_split: 字词级字幕需要 LLM 语义断句
        3. need_llm_translate: 翻译服务为 LLM 通道
           （DeepLx/Bing/Google 是免费接口, 无需 LLM 配置）
        """
        need_llm_optimize = bool(subtitle_config.need_optimize)

        need_llm_split = asr_data.is_word_timestamp()

        _non_llm_services = (
            TranslatorServiceEnum.DEEPLX,
            TranslatorServiceEnum.BING,
            TranslatorServiceEnum.GOOGLE,
            TranslatorServiceEnum.BAIDU,
            TranslatorServiceEnum.TENCENT,
        )
        need_llm_translate = (
            bool(subtitle_config.need_translate)
            and subtitle_config.translator_service not in _non_llm_services
        )

        return need_llm_optimize or need_llm_split or need_llm_translate

    def callback(self, result: List[SubtitleProcessData]):
        # 线程被停止/销毁后, 后台线程池可能仍回调此处, 此时 Qt C++ 对象
        # 已删除, emit 会抛 RuntimeError。静默忽略即可。
        try:
            self.finished_subtitle_length += len(result)
            # 简单计算当前进度（0-100%）
            progress = min(int((self.finished_subtitle_length / max(self.subtitle_length, 1)) * 100), 100)
            # 阶段词随实际阶段变化: "校正"/"翻译", 不再一律显示"处理"
            self.progress.emit(progress, self.tr("{0}% {1}字幕").format(progress, self._stage_text))
            # 转换为字典格式供UI使用
            result_dict = {
                str(data.index): data.translated_text or data.optimized_text or data.original_text
                for data in result
            }
            self.update.emit(result_dict)
        except RuntimeError:
            pass

    def _shutdown_workers(self):
        """释放断句器/优化器/翻译器内部的线程池。

        这三者都持有 ThreadPoolExecutor(非守护线程)。旧实现只在外部调用
        stop() 时才释放 —— 任务**正常跑完**这一路径从不关闭，于是每处理
        一次字幕就残留一批空闲线程，窗口关闭后还会阻塞解释器退出。
        """
        with managed_workers(self.splitter, self.optimizer, self.translator):
            pass

    def stop(self):
        """停止所有处理"""
        try:
            # 先停止内部的线程池，否则窗口关闭后这些非守护线程会阻塞
            # 解释器退出，导致进程残留。
            self._shutdown_workers()

            # 终止线程
            self.terminate()
            # 等待最多3秒
            if not self.wait(3000):
                logger.warning("线程未能在3秒内正常停止")

            # 发送进度信号
            self.progress.emit(100, self.tr("已终止"))

        except Exception as e:
            logger.error(f"停止线程时出错：{str(e)}")
            try:
                self.progress.emit(100, self.tr("终止时发生错误"))
            except RuntimeError:
                pass


class RetranslateThread(QThread):
    """重新翻译选中行的轻量线程"""

    finished = pyqtSignal(dict)  # {key: translated_text}
    progress = pyqtSignal(int, str)  # (百分比, 状态描述)
    error = pyqtSignal(str)

    def __init__(self, selected_data: dict, subtitle_config: SubtitleConfig, file_name: str = ""):
        """
        selected_data: model._data 中选中的条目，键为行号字符串
        subtitle_config: 当前任务配置
        file_name: 用于日志上下文的文件名
        """
        super().__init__()
        self.selected_data = selected_data
        self.subtitle_config = subtitle_config
        self.file_name = file_name
        self.total = len(selected_data)
        self.done = 0

    def _callback(self, result: List[SubtitleProcessData]):
        self.done += len(result)
        pct = min(int(self.done / self.total * 100), 100)
        self.progress.emit(pct, self.tr("{0}% 翻译中").format(pct))

    def run(self):
        set_task_context(
            task_id=generate_task_id(),
            file_name=self.file_name,
            stage="translate",
        )
        try:
            config = self.subtitle_config
            if not config.target_language:
                raise Exception("目标语言未配置")

            # 设置 LLM 环境变量（LLM 翻译需要）
            if config.translator_service == TranslatorServiceEnum.OPENAI:
                if not (config.base_url and config.api_key and config.llm_model):
                    raise Exception("LLM API 未配置，请检查 LLM 配置")
                configure_llm(config.base_url, config.api_key)

            # 构建仅含选中行的 ASRData
            asr_data = ASRData.from_json(self.selected_data)

            # 与主流程保持一致: 拼上文件上下文与用户自定义翻译提示词,
            # 否则"重新翻译"的结果会偏离首次翻译的用词风格
            context_info = (
                f'The subtitles below are from a file named "{self.file_name}". '
                "Use this context to improve accuracy if needed.\n"
            )
            custom_prompt = context_info + (config.custom_prompt_text or "") + "\n"

            # 创建翻译器并翻译
            translator = create_translator_from_config(
                config, custom_prompt=custom_prompt, callback=self._callback
            )
            # 翻译器持有 ThreadPoolExecutor(非守护线程)，正常跑完也要释放，
            # 否则每次"重新翻译"泄漏一批线程并阻塞进程退出（与主流程同类缺陷）
            with managed_workers(translator):
                asr_data = translator.translate_subtitle(asr_data)

            # 构建 {原始行号: translated_text} 映射
            keys = list(self.selected_data.keys())
            result = {
                keys[i]: seg.translated_text
                for i, seg in enumerate(asr_data.segments)
            }
            self.finished.emit(result)

        except Exception as e:
            logger.exception(f"重新翻译失败: {e}")
            self.error.emit(str(e))
        finally:
            clear_task_context()
