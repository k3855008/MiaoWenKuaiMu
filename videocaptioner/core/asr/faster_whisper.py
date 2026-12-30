import functools
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple, Union

# GPUtil 延迟导入：其导入连带 distutils/setuptools 约 0.23s，启动期回避。
# 首次调用 _get_gputil() 时加载，并补打 CREATE_NO_WINDOW 补丁。
_GPUTIL = None
_GPUTIL_LOADED = False


def _get_gputil():
    """延迟获取 GPUtil 模块（不可用时返回 None），首次加载时打 Popen 补丁"""
    global _GPUTIL, _GPUTIL_LOADED
    if not _GPUTIL_LOADED:
        _GPUTIL_LOADED = True
        try:
            import GPUtil

            _GPUTIL = GPUtil
        except ImportError:
            _GPUTIL = None
    if _GPUTIL is not None:
        import videocaptioner as _vc

        _vc.patch_gputil_popen()
    return _GPUTIL


from ..utils.logger import setup_logger  # noqa: E402
from ..utils.subprocess_helper import StreamReader  # noqa: E402
from .asr_data import ASRData, ASRDataSeg  # noqa: E402
from .base import BaseASR  # noqa: E402
from .status import ASRStatus  # noqa: E402

logger = setup_logger("faster_whisper")


def _get_gpu_names_via_nvidia_smi() -> List[str]:
    """通过 nvidia-smi 获取 GPU 名称列表（GPUtil 不可用时的兜底）。

    Returns:
        GPU 名称列表，如 ["NVIDIA GeForce RTX 3080", "NVIDIA GeForce GTX 1080"]
    """
    try:
        # nvidia-smi --query-gpu=name --format=csv,noheader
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
            logger.debug(f"nvidia-smi detected GPUs: {names}")
            return names
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as e:
        logger.debug(f"nvidia-smi 不可用或执行失败: {e}")
    except Exception as e:
        logger.debug(f"nvidia-smi 执行异常: {e}")
    return []


def _get_all_gpu_names() -> List[str]:
    """获取所有 GPU 名称，优先使用 GPUtil，失败则回退 nvidia-smi。

    Returns:
        GPU 名称列表
    """
    # 1. 尝试 GPUtil（延迟加载）
    gputil = _get_gputil()
    if gputil is not None:
        try:
            gpus = gputil.getGPUs()
            names = [gpu.name for gpu in gpus]
            if names:
                logger.debug(f"GPUtil detected GPUs: {names}")
                return names
        except Exception as e:
            logger.debug(f"GPUtil 检测失败，尝试 nvidia-smi: {e}")

    # 2. 回退 nvidia-smi
    names = _get_gpu_names_via_nvidia_smi()
    if names:
        return names

    # 3. 都失败
    logger.warning("GPU 检测失败：GPUtil 未安装/异常，且 nvidia-smi 不可用。将无法针对架构优化 compute_type。")
    return []


@functools.lru_cache(maxsize=1)
def is_rtx_50_series() -> bool:
    """检测是否为 RTX 50 系显卡(结果缓存, 避免每次转录重复查询 GPU)"""
    gpu_names = _get_all_gpu_names()
    if not gpu_names:
        logger.debug("未检测到 GPU，无法判断 RTX 50 系列")
        return False
    for gpu_name in gpu_names:
        gpu_name_lower = gpu_name.lower()
        # 检测是否包含 50 系列标识，如 RTX 5090, RTX 5080 等
        if re.search(r"rtx\s*50\d{2}", gpu_name_lower):
            logger.debug(f"Detected RTX 50 系显卡: {gpu_name}")
            return True
    return False


# Pascal 架构显卡名单(消费级 GTX 10 系 / MX 系 / 部分 P 系专业卡)。
# 注意 GTX 16 系是 Turing 架构(CC 7.5), 不在名单内。
_PASCAL_GPU_RE = re.compile(
    r"(?:geforce\s+)?(?:gtx|gt)\s*10[3-8]\d{0,2}\b"
    r"|\bmx\s*(?:150|250|330)\b"
    r"|\bp10[246]\b|\bp40\b|\bp4\b",
    re.IGNORECASE,
)


@functools.lru_cache(maxsize=1)
def is_pascal_gpu() -> bool:
    """检测是否为 Pascal 架构显卡(如 GTX 1080)。

    Pascal 消费卡(CC 6.1)没有 Tensor Core, fp16 吞吐只有 fp32 的
    1/64; 但支持 DP4A int8 指令 —— --compute_type int8 是该架构
    的最快且最省显存配置。结果缓存避免每次转录重复查询 GPU。
    """
    gpu_names = _get_all_gpu_names()
    if not gpu_names:
        logger.debug("未检测到 GPU，无法判断 Pascal 架构")
        return False
    for gpu_name in gpu_names:
        if _PASCAL_GPU_RE.search(gpu_name):
            logger.debug(f"Detected Pascal 显卡: {gpu_name} -> compute_type int8")
            return True
    return False


# Turing/Ampere/Ada 架构检测正则（用于补充 compute_type 选择）
_TURING_GPU_RE = re.compile(
    r"(?:geforce\s+)?(?:gtx|rtx)\s*16\d{2}\b"   # GTX 1650/1660
    r"|(?:geforce\s+)?rtx\s*20[6-8]\d{0,2}\b"    # RTX 2060/2070/2080
    r"|\b(t4|t4g)\b",                             # Tesla T4
    re.IGNORECASE,
)

_AMPERE_GPU_RE = re.compile(
    r"(?:geforce\s+)?rtx\s*30[5-9]\d{0,2}\b"     # RTX 3050-3090
    r"|(?:geforce\s+)?rtx\s*a?2000\b"             # RTX A2000
    r"|\b(a100|a10g|a30|a40)\b",                  # Ampere 专业卡
    re.IGNORECASE,
)

_ADA_GPU_RE = re.compile(
    r"(?:geforce\s+)?rtx\s*40[5-9]\d{0,2}\b"     # RTX 4050-4090
    r"|\b(rtx\s*6000|rtx\s*5000|rtx\s*4000)\b"   # Ada 专业卡
    r"|\bl40\b|\bl4\b",
    re.IGNORECASE,
)


@functools.lru_cache(maxsize=1)
def detect_gpu_architecture() -> Tuple[str, str]:
    """检测 GPU 架构和推荐的 compute_type。

    Returns:
        (architecture_name, recommended_compute_type)
        architecture_name: "pascal" | "turing" | "ampere" | "ada" | "rtx50" | "unknown"
        recommended_compute_type: "int8" | "float16" | "bfloat16" | "auto"
    """
    gpu_names = _get_all_gpu_names()
    if not gpu_names:
        return ("unknown", "auto")

    # 合并所有 GPU 名称用于检测（多卡取最高架构）
    all_names = " ".join(gpu_names).lower()

    # 检测优先级：RTX 50 > Ada > Ampere > Turing > Pascal
    if re.search(r"rtx\s*50\d{2}", all_names):
        return ("rtx50", "float16")  # RTX 50 系列：float16
    if _ADA_GPU_RE.search(all_names):
        return ("ada", "bfloat16")   # Ada (RTX 40)：bfloat16 最优，float16 兼容
    if _AMPERE_GPU_RE.search(all_names):
        return ("ampere", "float16") # Ampere (RTX 30)：float16
    if _TURING_GPU_RE.search(all_names):
        return ("turing", "float16") # Turing (RTX 20/GTX 16)：float16 支持较好，int8 也可
    if _PASCAL_GPU_RE.search(all_names):
        return ("pascal", "int8")    # Pascal (GTX 10)：int8

    return ("unknown", "auto")


class FasterWhisperASR(BaseASR):
    """Faster-Whisper local ASR implementation.

    Runs whisper model locally using faster-whisper/faster-whisper-xxl binary.
    Supports CPU/CUDA acceleration and various VAD methods.
    """

    def __init__(
        self,
        audio_input: Union[str, bytes],
        faster_whisper_program: str,
        whisper_model: str,
        model_dir: str,
        language: str = "zh",
        device: str = "cpu",
        output_dir: Optional[str] = None,
        output_format: str = "srt",
        use_cache: bool = False,
        need_word_time_stamp: bool = False,
        # VAD 相关参数
        vad_filter: bool = True,
        vad_threshold: float = 0.4,
        vad_method: str = "",  # https://github.com/Purfview/whisper-standalone-win/discussions/231
        # 音频处理
        ff_mdx_kim2: bool = False,
        # 文本处理参数
        one_word: int = 0,
        sentence: bool = False,
        max_line_width: int = 100,
        max_line_count: int = 1,
        max_comma: int = 20,
        max_comma_cent: int = 50,
        prompt: Optional[str] = None,
        faster_whisper_bin_dir: str = "",
    ):
        super().__init__(audio_input, use_cache)

        # 基本参数
        self.model_dir = str(model_dir or "").strip()
        self.bin_dir = (faster_whisper_bin_dir or "").strip()
        self.need_word_time_stamp = need_word_time_stamp
        self.language = language
        self.device = device
        self.output_dir = output_dir
        self.output_format = output_format

        # VAD 参数
        self.vad_filter = vad_filter
        self.vad_threshold = vad_threshold
        self.vad_method = vad_method

        # 音频处理参数
        self.ff_mdx_kim2 = ff_mdx_kim2

        # 文本处理参数
        self.one_word = one_word
        self.sentence = sentence
        self.max_line_width = max_line_width
        self.max_line_count = max_line_count
        self.max_comma = max_comma
        self.max_comma_cent = max_comma_cent
        self.prompt = prompt

        self.process = None

        # 断句宽度
        if self.language in ["zh", "ja", "ko"]:
            self.max_line_width = 30
        else:
            self.max_line_width = 90

        # 断句选项
        if self.need_word_time_stamp:
            # 词级时间戳管线（语义断句）必须 one_word=1
            self.one_word = 1
        elif self.one_word:
            # 用户显式开启「语义断句」（模型管理页）: 让转录程序输出
            # 字词级时间戳, 后续由断句管线基于词级时间戳合并语义断句
            self.one_word = 1
            self.sentence = False
        else:
            self.one_word = 0
            self.sentence = True

        # 解析可执行程序路径(用户自定义程序位置优先, 不再依赖 PATH)
        self.faster_whisper_program = self._resolve_program(faster_whisper_program)

        # 解析实际模型目录名并做存在性预检查: 枚举值是裸名(large-v3-turbo),
        # 而 UI 下载/HF 标准目录名带 faster-whisper- 前缀, 两者必须对齐,
        # 否则 xxl 在 model_dir 下找不到模型直接失败
        self.model_path = self._resolve_model(whisper_model)

        # 设备与程序能力匹配: cuda 需要支持 GPU 的 xxl 版
        prog_name = Path(self.faster_whisper_program).name.lower()
        self.is_xxl = "xxl" in prog_name
        if self.device == "cuda" and not self.is_xxl:
            raise EnvironmentError(
                "GPU 转录需要 faster-whisper-xxl 程序, "
                f"当前程序: {self.faster_whisper_program}"
            )
        if not self.is_xxl:
            # 单文件版 faster-whisper.exe 不支持 --vad_method
            self.vad_method = ""

    def _resolve_model(self, whisper_model: str) -> str:
        """校验模型存在, 返回 xxl -m 参数值。

        xxl 的查找规则: -m <name> 时自动在 model_dir 下找
        faster-whisper-<name>/model.bin(自动加前缀) —— UI 下载保存的
        正是该命名, 因此 -m 必须传裸名, 不能带前缀。
        手动部署成裸名目录时 xxl 不识别, 预检查给出警告提示重命名。
        """
        model_dir = Path(self.model_dir)
        prefixed = model_dir / f"faster-whisper-{whisper_model}" / "model.bin"
        bare = model_dir / whisper_model / "model.bin"

        if prefixed.is_file():
            return whisper_model
        if bare.is_file():
            logger.warning(
                f"模型目录为裸名({bare}), 转录程序要求 {prefixed} 命名; "
                "若转录失败请将模型目录重命名为 faster-whisper- 前缀"
            )
            return whisper_model
        raise FileNotFoundError(
            "模型文件不存在。已检查: "
            + f"{prefixed} | {bare}。"
            + "请到设置页『模型管理』下载模型, 或检查『模型位置』设置。"
        )

    def _resolve_program(self, configured_program: str) -> str:
        """解析 faster-whisper 可执行程序路径。

        优先级:
        1. 显式配置的程序路径(指向具体文件且存在)
        2. 程序目录(用户自定义位置)下的已知布局, 含 7z 嵌套解压、
           直接选到 Faster-Whisper-XXL 目录本身等情况
        3. PATH 环境变量 (shutil.which) 兜底
        全部失败时抛出带搜索清单的异常, 便于定位配置问题。
        """
        tried: List[str] = []
        is_win = os.name == "nt"
        xxl_name = "faster-whisper-xxl.exe" if is_win else "faster-whisper-xxl"
        cpu_name = "faster-whisper.exe" if is_win else "faster-whisper"

        # 1. 显式配置的路径
        if configured_program:
            p = Path(configured_program)
            if p.is_file():
                return str(p)
            tried.append(f"(配置){configured_program}")

        # 2. 程序目录下的已知布局
        if self.bin_dir:
            bin_path = Path(self.bin_dir)
            for c in (
                bin_path / "Faster-Whisper-XXL" / xxl_name,
                bin_path / xxl_name,
                bin_path / cpu_name,
            ):
                tried.append(str(c))
                if c.is_file():
                    return str(c)
            # 兜底: 目录树前 3 层内搜索(覆盖 7z 嵌套解压等布局)
            base_depth = len(bin_path.parts)
            try:
                for p in bin_path.rglob(xxl_name):
                    if len(p.parts) - base_depth <= 3:
                        return str(p)
            except OSError:
                pass

        # 3. PATH 兜底
        for n in (xxl_name, cpu_name):
            w = shutil.which(n)
            if w:
                return w
            tried.append(f"(PATH){n}")

        raise EnvironmentError(
            "faster-whisper 程序未找到。已尝试: "
            + " | ".join(tried)
            + "。请到设置页『模型管理』确认程序位置或下载程序。"
        )

    def _build_command(self, audio_input: str) -> List[str]:
        """Build command line arguments for faster-whisper."""

        cmd = [
            str(self.faster_whisper_program),
            "-m",
            str(self.model_path),
            # "--verbose", "true",
            "--print_progress",
        ]

        # 添加模型目录参数
        if self.model_dir:
            cmd.extend(["--model_dir", str(self.model_dir)])

        cmd.extend([str(audio_input), "-d", self.device, "--output_format", self.output_format])

        # 有指定语言才传 -l，空字符串让 faster-whisper 自动检测
        if self.language:
            cmd.extend(["-l", self.language])

        # 输出目录
        if self.output_dir:
            cmd.extend(["-o", str(self.output_dir)])
        else:
            cmd.extend(["-o", "source"])

        # VAD 相关参数
        if self.vad_filter:
            cmd.extend(
                [
                    "--vad_filter",
                    "true",
                    "--vad_threshold",
                    f"{self.vad_threshold:.2f}",
                ]
            )
            if self.vad_method:
                cmd.extend(["--vad_method", self.vad_method])
        else:
            cmd.extend(["--vad_filter", "false"])

        # 人声分离(注意: program 是解析后的完整路径, 必须判断文件名而非整串)
        prog_stem = Path(self.faster_whisper_program).stem.lower()
        if self.ff_mdx_kim2 and "xxl" in prog_stem:
            cmd.append("--ff_mdx_kim2")

        # 文本处理参数
        if self.one_word:
            self.one_word = 1
        else:
            self.one_word = 0
        if self.one_word in [0, 1, 2]:
            cmd.extend(["--one_word", str(self.one_word)])

        if self.sentence:
            cmd.extend(
                [
                    "--sentence",
                    "--max_line_width",
                    str(self.max_line_width),
                    "--max_line_count",
                    str(self.max_line_count),
                    "--max_comma",
                    str(self.max_comma),
                    "--max_comma_cent",
                    str(self.max_comma_cent),
                ]
            )

        # 提示词
        if self.prompt:
            cmd.extend(["--initial_prompt", self.prompt])

        # 完成的提示音
        cmd.extend(["--beep_off"])

        # 按显卡架构选择计算类型(仅 GPU 模式; CPU 上 float16 会直接报错,
        # int8 在 CPU 上也会覆盖用户默认的量化行为, 因此限定 cuda):
        # - RTX 50 系 (Blackwell): float16 (官方推荐)
        # - Ada (RTX 40 系): bfloat16 最优，float16 兼容
        # - Ampere (RTX 30 系): float16
        # - Turing (RTX 20 / GTX 16): float16 (int8 也可)
        # - Pascal (GTX 10 系): int8 (无 Tensor Core, fp16 极慢，DP4A int8 最快)
        # - 未知/其它: auto (由 faster-whisper 内部默认决定)
        if self.device == "cuda":
            arch, compute_type = detect_gpu_architecture()
            if compute_type != "auto":
                cmd.extend(["--compute_type", compute_type])
                logger.info(f"GPU 架构: {arch}, 设置 compute_type={compute_type}")
            else:
                logger.info(f"GPU 架构: {arch}, 使用 faster-whisper 默认 compute_type")

        # 关闭跨段上下文携带: 字幕场景可显著减少重复/幻觉文本
        # (与 _make_segments 的幻觉过滤配合), 且略微提速
        cmd.extend(["--condition_on_previous_text", "false"])

        return cmd

    def _make_segments(self, resp_data: str) -> List[ASRDataSeg]:
        asr_data = ASRData.from_srt(resp_data)

        # 幻觉文本关键词列表
        hallucination_keywords = [
            "请不吝点赞 订阅 转发",
            "打赏支持明镜",
        ]
        # 过滤掉音乐标记和幻觉文本
        filtered_segments = []
        for seg in asr_data.segments:
            text = seg.text.strip()

            # 跳过音乐标记
            if text.startswith(("【", "[", "(", "（")):
                continue

            # 跳过包含幻觉关键词的文本
            if any(keyword in text for keyword in hallucination_keywords):
                continue

            filtered_segments.append(seg)

        return filtered_segments

    def _run(
        self, callback: Optional[Callable[[int, str], None]] = None, **kwargs: Any
    ) -> str:
        def _default_callback(x, y):
            pass

        if callback is None:
            callback = _default_callback

        with tempfile.TemporaryDirectory() as temp_path:
            temp_dir = Path(temp_path)
            # 分块模式下 bytes 输入是 mp3 数据, 扩展名必须匹配内容,
            # 否则依赖 ffmpeg 的格式容错才能解析
            if isinstance(self.audio_input, str):
                media_path = temp_dir / "audio.wav"
                shutil.copy2(self.audio_input, media_path)
            else:
                if not self.file_binary:
                    raise ValueError("No audio data available")
                media_path = temp_dir / "audio.mp3"
                media_path.write_bytes(self.file_binary)
            output_path = media_path.with_suffix(".srt")

            cmd = self._build_command(str(media_path))

            logger.debug("Faster Whisper command: %s", " ".join(cmd))
            # 分阶段进度模型：人声分离是 xxl 内部先于转录执行的独立阶段，
            # 两阶段各占独立进度区间并各自单调钳制。旧实现共用 5→95 区间 +
            # 全局钳制，分离阶段跑满 100% 后转录进度被钳死在 95% 全程冻结。
            separation_enabled = self.ff_mdx_kim2 and self.is_xxl
            if separation_enabled:
                callback(*ASRStatus.SEPARATING.callback_tuple())
            else:
                callback(*ASRStatus.TRANSCRIBING.with_progress(5))

            self.process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="ignore",
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )

            # 使用 StreamReader 处理输出
            reader = StreamReader(self.process)
            reader.start_reading()

            is_finish = False
            error_msg = ""
            recent_lines = []  # 最近输出(失败时附带, 便于定位空错误)
            # 阶段状态机：separation_enabled 时先处于人声分离(区间 5→40)，
            # 见到转录关键词行切入转录(区间 40→95)；未开分离直接转录(5→95)。
            # 注意 xxl 此 fork 输出中文提示（"正在提取人声""正在转录视频"），
            # 关键词必须中英文双份，否则阶段切换永不触发。
            stage = "separate" if separation_enabled else "transcribe"
            stage_lo, stage_hi = (5, 40) if separation_enabled else (5, 95)
            last_sent = stage_lo
            saw_separation_keyword = not separation_enabled
            separated_announced = False
            pct_seen = False

            def _announce_separated():
                # 分离→转录切换事件，只发一次，防关键词行重复刷屏。
                # 事件进度取 41（SEPARATED）：分离 100% 已把 last_sent 推到
                # 40，事件若取 40 会被 UI 单调钳制吞掉，用户看不到切换提示
                nonlocal stage, stage_lo, stage_hi, last_sent, separated_announced
                if not separated_announced:
                    separated_announced = True
                    logger.info("人声分离完成，进入语音转录阶段")
                    callback(*ASRStatus.SEPARATED.callback_tuple())
                    last_sent = max(last_sent, 41)
                stage = "transcribe"
                stage_lo, stage_hi = 40, 95
                last_sent = max(last_sent, stage_lo)

            # 实时处理输出
            while True:
                # 检查进程状态
                if self.process.poll() is not None:
                    # 进程已ended，Reading剩余输出
                    for stream_name, line in reader.get_remaining_output():
                        line = line.strip()
                        if line:
                            recent_lines.append(line)
                            if "error" in line:
                                error_msg += line
                            else:
                                logger.debug(line)
                    break

                # Reading输出
                output = reader.get_output(timeout=0.1)
                if output:
                    stream_name, line = output
                    line = line.strip()
                    if line:
                        recent_lines.append(line)
                        if len(recent_lines) > 15:
                            recent_lines.pop(0)
                        lower_line = line.lower()
                        # 阶段识别（中文为主、英文兜底，适配不同 xxl 版本）
                        if any(
                            k in lower_line
                            for k in (
                                "vocal", "separat", "mdx", "demux",
                                "提取人声", "人声分离",
                            )
                        ):
                            saw_separation_keyword = True
                        elif any(
                            k in lower_line
                            for k in (
                                "transcrib", "detected language", "vad",
                                "转录", "识别",
                            )
                        ):
                            # 分离未开始/进行中就出现的"正在转录视频"总横幅
                            # 不算切换信号；必须见过分离行才允许切入转录阶段
                            if separation_enabled and saw_separation_keyword:
                                _announce_separated()
                        # 解析进度百分比：映射进当前阶段区间，阶段内单调递增
                        if match := re.search(r"(\d+)%", line):
                            if not pct_seen:
                                pct_seen = True
                                logger.info(
                                    "转录程序进度输出已接入，当前阶段: %s",
                                    "人声分离" if stage == "separate" else "语音转录",
                                )
                            # 开分离但从未见分离关键词行却已出百分比：
                            # 视为 xxl 版本差异，按转录阶段处理，避免进度
                            # 长期压在 5→40 区间
                            if (
                                separation_enabled
                                and stage == "separate"
                                and not saw_separation_keyword
                            ):
                                _announce_separated()
                            progress = min(max(int(match.group(1)), 0), 100)
                            if progress == 100:
                                is_finish = True
                            mapped = int(
                                stage_lo + (stage_hi - stage_lo) * progress / 100
                            )
                            mapped = min(mapped, stage_hi)
                            if mapped > last_sent:
                                last_sent = mapped
                                # 消息直接带 xxl 输出的本阶段真实百分比
                                # （进度环显示的是全局映射值，两者都是真实数据）
                                stage_name = (
                                    "人声分离" if stage == "separate" else "转录"
                                )
                                callback(mapped, f"{stage_name}中 {progress}%")
                        if "Subtitles are written to" in line:
                            is_finish = True
                            callback(*ASRStatus.RECOGNIZED.callback_tuple())
                        if "error" in line or "Error" in line:
                            error_msg += line
                            logger.error(line)
                        else:
                            logger.debug(line)

            if not is_finish:
                # xxl 找不到模型等情况下退出码为 0 且输出不含 "error",
                # 必须把最近输出带进错误信息, 否则界面只显示空错误无法排查
                output_tail = "\n".join(recent_lines[-10:])
                logger.error(
                    "Faster Whisper Error: %s | exit=%s | tail:\n%s",
                    error_msg,
                    self.process.returncode,
                    output_tail,
                )
                raise RuntimeError(
                    error_msg
                    or f"转录程序异常退出(退出码 {self.process.returncode})。最近输出:\n{output_tail}"
                )

            # 判断是否识别成功
            if not output_path.exists():
                logger.debug("Faster Whisper 返回值: %s", self.process.returncode)
                raise RuntimeError(f"Faster Whisper 输出文件不存在: {output_path}")

            logger.debug("Faster Whisper ASR completed")

            callback(*ASRStatus.COMPLETED.callback_tuple())

            return output_path.read_text(encoding="utf-8")

    def _get_key(self):
        """获取缓存key"""
        cmd = self._build_command("")
        cmd_hash = hashlib.md5(str(cmd).encode()).hexdigest()
        return f"{self.crc32_hex}-{cmd_hash}"
