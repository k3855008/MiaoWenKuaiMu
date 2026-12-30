# coding:utf-8
import os
from enum import Enum
from pathlib import Path

from PyQt5.QtCore import QLocale
from PyQt5.QtGui import QColor
from qfluentwidgets import (
    BoolValidator,
    ConfigItem,
    ConfigSerializer,
    EnumSerializer,
    FolderValidator,
    OptionsConfigItem,
    OptionsValidator,
    QConfig,
    RangeConfigItem,
    RangeValidator,
    Theme,
    qconfig,
)

from videocaptioner.config import APPDATA_PATH, BIN_PATH, MODEL_PATH, SETTINGS_PATH, WORK_PATH
from videocaptioner.core.entities import (
    FasterWhisperModelEnum,
    LLMServiceEnum,
    SubtitleLayoutEnum,
    SubtitleRenderModeEnum,
    TranscribeLanguageEnum,
    TranscribeModelEnum,
    TranscribeOutputFormatEnum,
    TranslatorServiceEnum,
    VadMethodEnum,
    VideoQualityEnum,
    WhisperModelEnum,
)
from videocaptioner.core.translate.types import TargetLanguage
from videocaptioner.core.utils.platform_utils import get_available_transcribe_models
from videocaptioner.core.utils.secret_store import decrypt_secret, encrypt_secret


class Language(Enum):
    """软件语言"""

    CHINESE_SIMPLIFIED = QLocale(QLocale.Chinese, QLocale.China)
    CHINESE_TRADITIONAL = QLocale(QLocale.Chinese, QLocale.HongKong)
    ENGLISH = QLocale(QLocale.English)
    AUTO = QLocale()


class LanguageSerializer(ConfigSerializer):
    """Language serializer"""

    def serialize(self, language):
        return language.value.name() if language != Language.AUTO else "Auto"

    def deserialize(self, value: str):
        return Language(QLocale(value)) if value != "Auto" else Language.AUTO


class SecretSerializer(ConfigSerializer):
    """API Key 加密序列化器。

    保存时用 DPAPI 加密为 ``dpapi::<base64>``，读取时解密；旧明文值、
    空值、解密失败均透明透传，保证向后兼容与不崩溃。
    """

    def serialize(self, value):
        return encrypt_secret(value or "")

    def deserialize(self, value: str):
        return decrypt_secret(value or "")


class PlatformAwareTranscribeModelValidator(OptionsValidator):
    """平台相关的转录模型验证器，在 macOS 上自动过滤掉 FasterWhisper"""

    def __init__(self):
        # 不调用父类的 __init__，因为我们要自定义 options
        self._options = get_available_transcribe_models()

    @property
    def options(self):
        return self._options

    def validate(self, value):
        return value in self._options

    def correct(self, value):
        return value if self.validate(value) else self._options[0]


class Config(QConfig):
    """应用配置"""

    # LLM配置
    llm_service = OptionsConfigItem(
        "LLM",
        "LLMService",
        LLMServiceEnum.OPENAI,
        OptionsValidator(LLMServiceEnum),
        EnumSerializer(LLMServiceEnum),
    )

    # 网络代理开关：关闭 = 所有请求直连；开启 = 自动检测本机代理供外网使用
    llm_proxy_enabled = ConfigItem("LLM", "LLM_Proxy_Enabled", False)
    # 手动代理地址（留空则自动检测），如 http://127.0.0.1:7890
    llm_proxy_url = ConfigItem("LLM", "LLM_Proxy_URL", "")

    openai_model = ConfigItem("LLM", "OpenAI_Model", "gpt-4o-mini")
    openai_api_key = ConfigItem("LLM", "OpenAI_API_Key", "", serializer=SecretSerializer())
    openai_api_base = ConfigItem("LLM", "OpenAI_API_Base", "https://api.openai.com/v1")

    silicon_cloud_model = ConfigItem("LLM", "SiliconCloud_Model", "gpt-4o-mini")
    silicon_cloud_api_key = ConfigItem("LLM", "SiliconCloud_API_Key", "", serializer=SecretSerializer())
    silicon_cloud_api_base = ConfigItem(
        "LLM", "SiliconCloud_API_Base", "https://api.siliconflow.cn/v1"
    )

    deepseek_model = ConfigItem("LLM", "DeepSeek_Model", "deepseek-chat")
    deepseek_api_key = ConfigItem("LLM", "DeepSeek_API_Key", "", serializer=SecretSerializer())
    deepseek_api_base = ConfigItem(
        "LLM", "DeepSeek_API_Base", "https://api.deepseek.com/v1"
    )

    ollama_model = ConfigItem("LLM", "Ollama_Model", "qwen3:8b")
    ollama_api_key = ConfigItem("LLM", "Ollama_API_Key", "ollama", serializer=SecretSerializer())
    ollama_api_base = ConfigItem("LLM", "Ollama_API_Base", "http://localhost:11434/v1")

    lm_studio_model = ConfigItem("LLM", "LmStudio_Model", "qwen2.5:7b")
    lm_studio_api_key = ConfigItem("LLM", "LmStudio_API_Key", "lmstudio", serializer=SecretSerializer())
    lm_studio_api_base = ConfigItem(
        "LLM", "LmStudio_API_Base", "http://localhost:1234/v1"
    )

    gemini_model = ConfigItem("LLM", "Gemini_Model", "gemini-pro")
    gemini_api_key = ConfigItem("LLM", "Gemini_API_Key", "", serializer=SecretSerializer())
    gemini_api_base = ConfigItem(
        "LLM",
        "Gemini_API_Base",
        "https://generativelanguage.googleapis.com/v1beta/openai/",
    )

    chatglm_model = ConfigItem("LLM", "ChatGLM_Model", "glm-4")
    chatglm_api_key = ConfigItem("LLM", "ChatGLM_API_Key", "", serializer=SecretSerializer())
    chatglm_api_base = ConfigItem(
        "LLM", "ChatGLM_API_Base", "https://open.bigmodel.cn/api/paas/v4"
    )

    # ------------------- 翻译配置 -------------------
    # 默认 LLM 大模型翻译(2026-10 实测: 微软免费翻译接口已被微软关闭,
    # 谷歌在国内需代理; LLM 翻译是国内用户唯一开箱直连可用的通道)
    translator_service = OptionsConfigItem(
        "Translate",
        "TranslatorServiceEnum",
        TranslatorServiceEnum.OPENAI,
        OptionsValidator(TranslatorServiceEnum),
        EnumSerializer(TranslatorServiceEnum),
    )
    need_reflect_translate = ConfigItem(
        "Translate", "NeedReflectTranslate", False, BoolValidator()
    )
    deeplx_endpoint = ConfigItem("Translate", "DeeplxEndpoint", "")
    # 微软翻译(Azure 官方 API): 引擎仍在, 但免费匿名通道已被微软关闭;
    # 用户填入 Azure「翻译器」资源密钥后继续可用(免费层每月 200 万字符)。
    # 留空走旧匿名流程(必然失败), 仅兼容自定义网关场景。
    bing_api_base = ConfigItem(
        "Translate", "BingApiBase", "https://api.cognitive.microsofttranslator.com"
    )
    bing_api_key = ConfigItem("Translate", "BingApiKey", "", serializer=SecretSerializer())
    bing_api_region = ConfigItem("Translate", "BingApiRegion", "")
    # 百度翻译开放平台(https://fanyi-api.baidu.com): 国内直连,
    # 免费额度普通版 5 万字符/月, 个人实名认证升高级版 100 万字符/月
    baidu_app_id = ConfigItem("Translate", "BaiduAppId", "")
    baidu_secret_key = ConfigItem(
        "Translate", "BaiduSecretKey", "", serializer=SecretSerializer()
    )
    # 腾讯云机器翻译(https://console.cloud.tencent.com/cam/capi 获取密钥):
    # 国内直连, 免费额度 500 万字符/月
    tencent_secret_id = ConfigItem("Translate", "TencentSecretId", "")
    tencent_secret_key = ConfigItem(
        "Translate", "TencentSecretKey", "", serializer=SecretSerializer()
    )
    batch_size = RangeConfigItem("Translate", "BatchSize", 10, RangeValidator(5, 50))
    thread_num = RangeConfigItem("Translate", "ThreadNum", 10, RangeValidator(1, 50))

    # ------------------- 转录配置 -------------------
    transcribe_model = OptionsConfigItem(
        "Transcribe",
        "TranscribeModel",
        # 默认本地 FasterWhisper：首次配置向导装的就是本地程序+模型，
        # 装完即可离线转录，无需在线 API 密钥
        TranscribeModelEnum.FASTER_WHISPER,
        PlatformAwareTranscribeModelValidator(),
        EnumSerializer(TranscribeModelEnum),
    )
    transcribe_output_format = OptionsConfigItem(
        "Transcribe",
        "OutputFormat",
        TranscribeOutputFormatEnum.SRT,
        OptionsValidator(TranscribeOutputFormatEnum),
        EnumSerializer(TranscribeOutputFormatEnum),
    )
    transcribe_language = OptionsConfigItem(
        "Transcribe",
        "TranscribeLanguage",
        TranscribeLanguageEnum.AUTO,
        OptionsValidator(TranscribeLanguageEnum),
        EnumSerializer(TranscribeLanguageEnum),
    )

    # ------------------- Whisper Cpp 配置 -------------------
    whisper_model = OptionsConfigItem(
        "Whisper",
        "WhisperModel",
        WhisperModelEnum.TINY,
        OptionsValidator(WhisperModelEnum),
        EnumSerializer(WhisperModelEnum),
    )

    # ------------------- Faster Whisper 配置 -------------------
    faster_whisper_program = ConfigItem(
        "FasterWhisper",
        "Program",
        "faster-whisper-xxl.exe",
    )
    faster_whisper_model = OptionsConfigItem(
        "FasterWhisper",
        "Model",
        FasterWhisperModelEnum.LARGE_V3_TURBO,
        OptionsValidator(FasterWhisperModelEnum),
        EnumSerializer(FasterWhisperModelEnum),
    )
    faster_whisper_model_dir = ConfigItem(
        "FasterWhisper", "ModelDir", str(MODEL_PATH)
    )
    faster_whisper_bin_dir = ConfigItem("FasterWhisper", "BinDir", "")
    faster_whisper_device = OptionsConfigItem(
        "FasterWhisper", "Device", "cuda", OptionsValidator(["cuda", "cpu"])
    )
    # VAD 参数
    faster_whisper_vad_filter = ConfigItem(
        "FasterWhisper", "VadFilter", True, BoolValidator()
    )
    faster_whisper_vad_threshold = RangeConfigItem(
        "FasterWhisper", "VadThreshold", 0.35, RangeValidator(0, 1)
    )
    faster_whisper_vad_method = OptionsConfigItem(
        "FasterWhisper",
        "VadMethod",
        VadMethodEnum.SILERO_V5,
        OptionsValidator(VadMethodEnum),
        EnumSerializer(VadMethodEnum),
    )
    # 人声提取（默认开启: 背景音乐大的视频识别更准, 仅 XXL 程序支持）
    faster_whisper_ff_mdx_kim2 = ConfigItem(
        "FasterWhisper", "FfMdxKim2", True, BoolValidator()
    )
    # 文本处理参数
    # 语义断句（词级输出）默认关闭: 开启会让转录程序输出逐字/逐词字幕,
    # 并触发 AI 语义断句步骤。默认句级输出与上游行为一致, 字幕不碎;
    # 需要词级时间戳（配合语义断句）时再显式开启。
    faster_whisper_one_word = ConfigItem(
        "FasterWhisper", "OneWord", False, BoolValidator()
    )
    # 提示词
    faster_whisper_prompt = ConfigItem("FasterWhisper", "Prompt", "")

    # ------------------- Whisper API 配置 -------------------
    whisper_api_base = ConfigItem("WhisperAPI", "WhisperApiBase", "")
    whisper_api_key = ConfigItem("WhisperAPI", "WhisperApiKey", "", serializer=SecretSerializer())
    whisper_api_model = OptionsConfigItem("WhisperAPI", "WhisperApiModel", "")
    whisper_api_prompt = ConfigItem("WhisperAPI", "WhisperApiPrompt", "")

    # ------------------- 字幕配置 -------------------
    need_optimize = ConfigItem("Subtitle", "NeedOptimize", False, BoolValidator())
    # 字幕翻译默认开启：首次配置向导已引导配置翻译服务，导入视频即可
    # 一键完成"优化+翻译"全流程
    need_translate = ConfigItem("Subtitle", "NeedTranslate", True, BoolValidator())
    need_split = ConfigItem("Subtitle", "NeedSplit", False, BoolValidator())
    target_language = OptionsConfigItem(
        "Subtitle",
        "TargetLanguage",
        TargetLanguage.SIMPLIFIED_CHINESE,
        OptionsValidator(TargetLanguage),
        EnumSerializer(TargetLanguage),
    )
    max_word_count_cjk = RangeConfigItem(
        "Subtitle", "MaxWordCountCJK", 28, RangeValidator(8, 100)
    )
    # 竖屏单独限制：0 = 自动按画面宽度与字号计算（默认）；
    # >0 = 竖屏视频断句时以该值为上限（仍不会超过宽度实测可容纳的字数）
    max_word_count_cjk_portrait = RangeConfigItem(
        "Subtitle", "MaxWordCountCJKPortrait", 0, RangeValidator(0, 100)
    )
    max_word_count_english = RangeConfigItem(
        "Subtitle", "MaxWordCountEnglish", 20, RangeValidator(8, 100)
    )
    custom_prompt_text = ConfigItem("Subtitle", "CustomPromptText", "")

    # ------------------- 字幕合成配置 -------------------
    soft_subtitle = ConfigItem("Video", "SoftSubtitle", False, BoolValidator())
    need_video = ConfigItem("Video", "NeedVideo", True, BoolValidator())
    video_quality = OptionsConfigItem(
        "Video",
        "VideoQuality",
        # 默认极高质量：合成耗时略长但画质最佳，向导一键流程的预期观感
        VideoQualityEnum.ULTRA_HIGH,
        OptionsValidator(VideoQualityEnum),
        EnumSerializer(VideoQualityEnum),
    )
    # 字幕样式默认开启: 打包新装用户没有任何本地配置, 关闭会导致生成的
    # 视频"没有字幕样式"(样式系统只在使用样式开启时生效)
    use_subtitle_style = ConfigItem("Video", "UseSubtitleStyle", True, BoolValidator())
    # 一次性默认值迁移标记（安装版从旧版数据目录迁移来的存量配置,
    # 里面写死的旧默认值需要纠正为新默认值; 只跑一次, 之后尊重用户选择）
    video_defaults_migrated = ConfigItem(
        "Video", "DefaultsMigrated", False, BoolValidator()
    )
    # 第二轮迁移标记（圆角字幕字号 28→42 等；与上一条分开，避免已迁移
    # 的机器因标记为 True 而跳过新增迁移项）
    rounded_style_migrated = ConfigItem(
        "Video", "RoundedStyleMigrated", False, BoolValidator()
    )
    # 第三轮迁移标记（品牌紫→品牌绿；独立标记，同上原因）
    theme_green_migrated = ConfigItem(
        "UI", "ThemeGreenMigrated", False, BoolValidator()
    )
    # 输出前缀迁移标记（旧默认"妙妙"→"妙幕"；独立标记只跑一次，
    # 否则用户手动改回的前缀每次启动都会被覆盖）
    output_prefix_migrated = ConfigItem(
        "Video", "OutputPrefixMigrated", False, BoolValidator()
    )
    # 模型/程序目录迁移标记：旧安装版把 AppData 托管路径写死进了
    # settings.json（当时 MODEL_PATH/BIN_PATH 默认就在 AppData），新版
    # 默认跟随软件安装位置 —— 存量值需一次性纠正
    model_dir_migrated = ConfigItem(
        "Video", "ModelDirMigrated", False, BoolValidator()
    )
    # 首次配置向导完成标记：False 时任务创建页显示「首次配置向导」
    # 醒目按钮，完成向导后置 True 并隐藏按钮；跳过向导不置位
    setup_wizard_completed = ConfigItem(
        "UI", "SetupWizardCompleted", False, BoolValidator()
    )

    # ------------------- 字幕样式配置 -------------------
    subtitle_style_name = ConfigItem("SubtitleStyle", "StyleName", "default")
    subtitle_layout = OptionsConfigItem(
        "SubtitleStyle",
        "Layout",
        SubtitleLayoutEnum.TRANSLATE_ON_TOP,
        OptionsValidator(SubtitleLayoutEnum),
        EnumSerializer(SubtitleLayoutEnum),
    )
    subtitle_preview_image = ConfigItem("SubtitleStyle", "PreviewImage", "")

    # 字幕渲染模式（默认 ASS 样式: 该模式下 7 个预设样式直接可见;
    # 圆角背景模式样式较少, 需要时用户可手动切换）
    subtitle_render_mode = OptionsConfigItem(
        "SubtitleStyle",
        "RenderMode",
        SubtitleRenderModeEnum.ASS_STYLE,
        OptionsValidator(SubtitleRenderModeEnum),
        EnumSerializer(SubtitleRenderModeEnum),
    )

    # 圆角背景模式配置（原文/主字幕；字号默认参考 ASS 样式的 42/32 体系）
    rounded_bg_font_name = ConfigItem("RoundedBgStyle", "FontName", "Noto Sans SC")
    rounded_bg_font_size = RangeConfigItem(
        "RoundedBgStyle", "FontSize", 42, RangeValidator(16, 120)
    )
    # 背景色（RGB；透明度由 BgOpacity 单独控制）
    rounded_bg_color = ConfigItem("RoundedBgStyle", "BgColor", "#191919")
    rounded_bg_opacity = RangeConfigItem(
        "RoundedBgStyle", "BgOpacity", 90, RangeValidator(0, 100)
    )
    rounded_bg_text_color = ConfigItem("RoundedBgStyle", "TextColor", "#FFFFFF")

    # 译文字幕（独立于原文设置）
    rounded_bg_translated_font_name = ConfigItem(
        "RoundedBgStyle", "TranslatedFontName", "Noto Sans SC"
    )
    rounded_bg_translated_font_size = RangeConfigItem(
        "RoundedBgStyle", "TranslatedFontSize", 32, RangeValidator(10, 120)
    )
    rounded_bg_translated_text_color = ConfigItem(
        "RoundedBgStyle", "TranslatedTextColor", "#FFFFFF"
    )
    rounded_bg_translated_bg_color = ConfigItem(
        "RoundedBgStyle", "TranslatedBgColor", "#191919"
    )
    rounded_bg_translated_bg_opacity = RangeConfigItem(
        "RoundedBgStyle", "TranslatedBgOpacity", 90, RangeValidator(0, 100)
    )
    # 主副字幕（原文/译文两块）之间的独立间距，可与块内行间距分开调节
    rounded_bg_dual_gap = RangeConfigItem(
        "RoundedBgStyle", "DualGap", 10, RangeValidator(-40, 200)
    )
    # 背景框宽度/高度调整（0=文字实际尺寸为基准；正数放大、负数缩小）
    rounded_bg_width_extra = RangeConfigItem(
        "RoundedBgStyle", "BgWidthExtra", 0, RangeValidator(-300, 300)
    )
    rounded_bg_height_extra = RangeConfigItem(
        "RoundedBgStyle", "BgHeightExtra", 0, RangeValidator(-300, 300)
    )

    rounded_bg_corner_radius = RangeConfigItem(
        "RoundedBgStyle", "CornerRadius", 12, RangeValidator(0, 50)
    )
    rounded_bg_padding_h = RangeConfigItem(
        "RoundedBgStyle", "PaddingH", 28, RangeValidator(4, 100)
    )
    rounded_bg_padding_v = RangeConfigItem(
        "RoundedBgStyle", "PaddingV", 14, RangeValidator(4, 50)
    )
    rounded_bg_margin_bottom = RangeConfigItem(
        "RoundedBgStyle", "MarginBottom", 60, RangeValidator(0, 300)
    )
    rounded_bg_line_spacing = RangeConfigItem(
        "RoundedBgStyle", "LineSpacing", 10, RangeValidator(0, 50)
    )
    rounded_bg_letter_spacing = RangeConfigItem(
        "RoundedBgStyle", "LetterSpacing", 0, RangeValidator(0, 20)
    )

    # ------------------- 批量处理配置 -------------------
    # 同时处理的任务数。默认为 1(串行)，避免多个 ASR/合成任务争抢 GPU 内存；
    # 机器性能足够时可调高以提升吞吐。
    batch_max_concurrent = RangeConfigItem(
        "Batch", "MaxConcurrent", 1, RangeValidator(1, 4)
    )

    # ------------------- 保存配置 -------------------
    work_dir = ConfigItem("Save", "Work_Dir", WORK_PATH, FolderValidator())
    # 合成视频的输出文件名前缀，形如 「【前缀】原文件名.mp4」。
    # 留空则不加前缀，直接沿用原文件名。
    output_prefix = ConfigItem("Save", "OutputPrefix", "妙幕")

    # ------------------- 软件页面配置 -------------------
    micaEnabled = ConfigItem("MainWindow", "MicaEnabled", False, BoolValidator())
    dpiScale = OptionsConfigItem(
        "MainWindow",
        "DpiScale",
        "Auto",
        OptionsValidator([1, 1.25, 1.5, 1.75, 2, "Auto"]),
        restart=True,
    )
    language = OptionsConfigItem(
        "MainWindow",
        "Language",
        Language.AUTO,
        OptionsValidator(Language),
        LanguageSerializer(),
        restart=True,
    )

    # ------------------- 更新配置 -------------------
    checkUpdateAtStartUp = ConfigItem(
        "Update", "CheckUpdateAtStartUp", True, BoolValidator()
    )

    # ------------------- 缓存配置 -------------------
    cache_enabled = ConfigItem("Cache", "CacheEnabled", True, BoolValidator())


cfg = Config()
cfg.themeMode.value = Theme.DARK
# 妙文快幕主题色（品牌绿：取 logo 渐变 #8FD3AE→#47946B 的中间色，
# 驱动导航选中/按钮/开关/进度条等全部强调色元素）
cfg.themeColor.value = QColor("#ff4c9d6b")
qconfig.load(SETTINGS_PATH, cfg)

# 品牌紫→品牌绿一次性迁移: 仅纠正存量的旧默认紫 #7C5CFF,
# 用户手动选过其他颜色的不动; 标记守卫只跑一次。
if not cfg.get(cfg.theme_green_migrated):
    _tc = cfg.get(cfg.themeColor)
    if _tc is not None and _tc.name(QColor.HexRgb).lower() == "#7c5cff":
        cfg.set(cfg.themeColor, QColor("#ff4c9d6b"))
    cfg.set(cfg.theme_green_migrated, True)

# 品牌前缀一次性迁移: 旧默认"妙妙"改为"妙幕"。独立标记只跑一次，
# 之后用户手动设置的任何前缀（包括改回"妙妙"）都持久保留。
if not cfg.get(cfg.output_prefix_migrated):
    if cfg.get(cfg.output_prefix) == "妙妙":
        cfg.set(cfg.output_prefix, "妙幕")
    cfg.set(cfg.output_prefix_migrated, True)

# 模型/程序目录一次性迁移：旧安装版在 settings.json 里把模型目录写死为
# 当时的默认值（AppData 托管路径），新版默认跟随软件安装位置。存量值若
# 属于旧托管路径则纠正为新默认 MODEL_PATH（安装目录可写优先，不可写自
# 动回退 AppData）；用户自选的其他目录一律不动。
if not cfg.get(cfg.model_dir_migrated):
    _managed_models = str(APPDATA_PATH / "models")
    _managed_bin = str(APPDATA_PATH / "bin")
    _localappdata = (os.environ.get("LOCALAPPDATA") or "").lower()

    def _is_stale_managed_dir(value: str, managed: str) -> bool:
        """判定存量目录值是否为旧版写死的托管路径（而非用户自选）"""
        v = (value or "").strip()
        if not v:
            return False
        if v.lower() == managed.lower():
            return True
        # 品牌改名时目录被整体 rename，settings 里的字符串仍指向旧名
        # 路径（已不存在）—— LOCALAPPDATA 下且目录不存在，也视为托管旧路径
        try:
            return bool(_localappdata) and _localappdata in v.lower() and not Path(v).exists()
        except (OSError, ValueError):
            return False

    try:
        if (
            _is_stale_managed_dir(cfg.get(cfg.faster_whisper_model_dir), _managed_models)
            and str(MODEL_PATH) != _managed_models
        ):
            cfg.set(cfg.faster_whisper_model_dir, str(MODEL_PATH))
        if (
            _is_stale_managed_dir(cfg.get(cfg.faster_whisper_bin_dir), _managed_bin)
            and str(BIN_PATH) != _managed_bin
        ):
            # 置空 = 跟随默认 BIN_PATH
            cfg.set(cfg.faster_whisper_bin_dir, "")
    except Exception:
        pass  # 迁移失败不阻断启动
    cfg.set(cfg.model_dir_migrated, True)

# 圆角字幕字号第二轮迁移: 旧预设默认 28 → 参考 ASS 体系的 42。
# 独立标记（第一轮标记在老安装版上已置 True, 不能挡住新增迁移项）;
# 自定义过其他字号的不动。
if not cfg.get(cfg.rounded_style_migrated):
    if cfg.get(cfg.rounded_bg_font_size) == 28:
        cfg.set(cfg.rounded_bg_font_size, 42)
    cfg.set(cfg.rounded_style_migrated, True)

# 一次性默认值迁移（安装版从旧版 VideoCaptioner 数据目录迁移来的存量
# 配置里, 之前版本运行时已把旧默认值写死; 在这里纠正为新默认值。
# 标记守卫只跑一次 —— 迁移后用户的手动修改始终被尊重）。
if not cfg.get(cfg.video_defaults_migrated):
    # 字幕样式: 存量 false 覆盖了新默认 True, 纠正回来
    if not cfg.get(cfg.use_subtitle_style):
        cfg.set(cfg.use_subtitle_style, True)
    # 渲染模式: 旧默认"圆角背景"→"ASS 样式"(该模式下预设样式列表完整)
    if cfg.get(cfg.subtitle_render_mode) == SubtitleRenderModeEnum.ROUNDED_BG:
        cfg.set(cfg.subtitle_render_mode, SubtitleRenderModeEnum.ASS_STYLE)
    # 高级参数（图三默认值）: 纠正存量旧默认
    if cfg.get(cfg.faster_whisper_vad_threshold) == 0.4:
        cfg.set(cfg.faster_whisper_vad_threshold, 0.35)
    if cfg.get(cfg.faster_whisper_vad_method) == VadMethodEnum.SILERO_V4:
        cfg.set(cfg.faster_whisper_vad_method, VadMethodEnum.SILERO_V5)
    if not cfg.get(cfg.faster_whisper_ff_mdx_kim2):
        cfg.set(cfg.faster_whisper_ff_mdx_kim2, True)
    # LLM 清理: 不把用户机器上的英伟达中转参数当作默认带给任何安装
    # （旧版数据目录迁移会带入; 客户全新机器本就没有, 此迁移只为测试机洗净）
    _llm_default_bases = {
        cfg.openai_api_key: (cfg.openai_api_base, "https://api.openai.com/v1"),
        cfg.silicon_cloud_api_key: (
            cfg.silicon_cloud_api_base,
            "https://api.siliconflow.cn/v1",
        ),
        cfg.deepseek_api_key: (cfg.deepseek_api_base, "https://api.deepseek.com/v1"),
    }
    for _key_item, (_base_item, _default_base) in _llm_default_bases.items():
        try:
            _base_val = str(cfg.get(_base_item) or "")
        except Exception:
            continue
        if "nvidia" in _base_val.lower():
            cfg.set(_base_item, _default_base)
            cfg.set(_key_item, "")
    cfg.set(cfg.video_defaults_migrated, True)
