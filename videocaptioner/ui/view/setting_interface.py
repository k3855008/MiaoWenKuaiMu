from concurrent.futures import ThreadPoolExecutor

import os

from PyQt5.QtCore import Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import QFileDialog, QLabel, QWidget
from qfluentwidgets import (
    ComboBoxSettingCard,
    CustomColorSettingCard,
    ExpandLayout,
    HyperlinkCard,
    InfoBar,
    MessageBox,
    OptionsSettingCard,
    PrimaryPushSettingCard,
    PushSettingCard,
    ScrollArea,
    SettingCardGroup,
    SwitchSettingCard,
    setTheme,
    setThemeColor,
)
from qfluentwidgets import FluentIcon as FIF

from videocaptioner.config import (
    DISPLAY_NAME,
    LICENSE_NAME,
    UPSTREAM_NAME,
    UPSTREAM_NOTICE,
    UPSTREAM_URL,
    VERSION,
    YEAR,
)
from videocaptioner.core.constant import (
    INFOBAR_DURATION_ERROR,
    INFOBAR_DURATION_SUCCESS,
    INFOBAR_DURATION_WARNING,
)
from videocaptioner.core.entities import LLMServiceEnum, TranscribeModelEnum, TranslatorServiceEnum
from videocaptioner.core.llm import check_whisper_connection
from videocaptioner.core.llm.check_llm import check_llm_connection, get_available_models
from videocaptioner.core.llm.client import configure_llm, is_local_base_url
from videocaptioner.core.translate.baidu_translator import BaiduTranslator
from videocaptioner.core.translate.base import SubtitleProcessData
from videocaptioner.ui.components.MySettingCard import RangeSpinBoxSettingCard
from videocaptioner.core.translate.bing_translator import BingTranslator
from videocaptioner.core.translate.deeplx_translator import DeepLXTranslator
from videocaptioner.core.translate.google_translator import GoogleTranslator
from videocaptioner.core.translate.llm_translator import LLMTranslator
from videocaptioner.core.translate.tencent_translator import TencentTranslator
from videocaptioner.core.utils.cache import clear_all_caches, disable_cache, enable_cache
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.signal_bus import signalBus
from videocaptioner.ui.components.SpinBoxSettingCard import DoubleSpinBoxSettingCard
from videocaptioner.ui.components.EditComboBoxSettingCard import EditComboBoxSettingCard
from videocaptioner.ui.components.LineEditSettingCard import LineEditSettingCard


class SettingInterface(ScrollArea):
    """设置界面"""

    def __init__(self, parent=None):
        super().__init__(parent=parent)
        self.setWindowTitle(self.tr("设置"))
        self.scrollWidget = QWidget()
        self.expandLayout = ExpandLayout(self.scrollWidget)
        self.settingLabel = QLabel(self.tr("设置"), self)

        # 初始化所有设置组
        self.__initGroups()
        # 初始化所有配置卡片
        self.__initCards()
        # 初始化界面
        self.__initWidget()
        # 初始化布局
        self.__initLayout()
        # 连接信号和槽
        self.__connectSignalToSlot()

    def __initGroups(self):
        """初始化所有设置组"""
        # 转录配置组
        self.transcribeGroup = SettingCardGroup(self.tr("转录配置"), self.scrollWidget)
        # LLM配置组
        self.llmGroup = SettingCardGroup(self.tr("LLM配置"), self.scrollWidget)
        # 翻译服务组
        self.translate_serviceGroup = SettingCardGroup(
            self.tr("翻译服务"), self.scrollWidget
        )
        # 翻译与优化组
        self.translateGroup = SettingCardGroup(self.tr("翻译与优化"), self.scrollWidget)
        # 字幕合成配置组
        self.subtitleGroup = SettingCardGroup(
            self.tr("字幕合成配置"), self.scrollWidget
        )
        # 保存配置组
        self.saveGroup = SettingCardGroup(self.tr("保存配置"), self.scrollWidget)
        # 个性化组
        self.personalGroup = SettingCardGroup(self.tr("个性化"), self.scrollWidget)
        # 关于组
        self.aboutGroup = SettingCardGroup(self.tr("关于"), self.scrollWidget)

    def __initCards(self):
        """初始化所有配置卡片"""

        # ASR 服务配置卡片
        self.__createASRServiceCards()

        # LLM配置卡片
        self.__createLLMServiceCards()

        # 翻译配置卡片
        self.__createTranslateServiceCards()

        # 翻译与优化配置卡片
        self.subtitleCorrectCard = SwitchSettingCard(
            FIF.EDIT,
            self.tr("字幕校正"),
            self.tr("字幕处理过程是否对生成的字幕错别字、名词等进行校正"),
            cfg.need_optimize,
            self.translateGroup,
        )
        self.subtitleTranslateCard = SwitchSettingCard(
            FIF.LANGUAGE,
            self.tr("字幕翻译"),
            self.tr("字幕处理过程是否对生成的字幕进行翻译"),
            cfg.need_translate,
            self.translateGroup,
        )
        self.targetLanguageCard = ComboBoxSettingCard(
            cfg.target_language,
            FIF.LANGUAGE,
            self.tr("目标语言"),
            self.tr("选择翻译字幕的目标语言"),
            texts=[lang.value for lang in cfg.target_language.validator.options],  # type: ignore
            parent=self.translateGroup,
        )

        # 字幕合成配置卡片
        self.subtitleStyleCard = HyperlinkCard(
            "",
            self.tr("修改"),
            FIF.FONT,
            self.tr("字幕样式"),
            self.tr("选择字幕的样式（颜色、大小、字体等）"),
            self.subtitleGroup,
        )
        self.subtitleLayoutCard = HyperlinkCard(
            "",
            self.tr("修改"),
            FIF.FONT,
            self.tr("字幕布局"),
            self.tr("选择字幕的布局（单语、双语）"),
            self.subtitleGroup,
        )
        self.needVideoCard = SwitchSettingCard(
            FIF.VIDEO,
            self.tr("需要合成视频"),
            self.tr("开启时触发合成视频，关闭时跳过"),
            cfg.need_video,
            self.subtitleGroup,
        )
        self.softSubtitleCard = SwitchSettingCard(
            FIF.FONT,
            self.tr("软字幕"),
            self.tr("开启时字幕可在播放器中关闭或调整，关闭时字幕烧录到视频画面上"),
            cfg.soft_subtitle,
            self.subtitleGroup,
        )
        self.videoQualityCard = ComboBoxSettingCard(
            cfg.video_quality,
            FIF.SPEED_HIGH,
            self.tr("视频合成质量"),
            self.tr("硬字幕视频合成时的质量等级（质量越高文件越大，编码时间越长）"),
            texts=[quality.value for quality in cfg.video_quality.validator.options],  # type: ignore
            parent=self.subtitleGroup,
        )

        # 保存配置卡片
        self.savePathCard = PushSettingCard(
            self.tr("工作文件夹"),
            FIF.SAVE,
            self.tr("工作目录路径"),
            cfg.get(cfg.work_dir),
            self.saveGroup,
        )

        self.openWorkDirCard = PushSettingCard(
            self.tr("打开目录"),
            FIF.FOLDER,
            self.tr("打开工作目录"),
            self.tr("查看转录、翻译生成的字幕文件"),
            self.saveGroup,
        )

        # 合成视频输出命名前缀
        self.outputPrefixCard = LineEditSettingCard(
            cfg.output_prefix,
            FIF.EDIT,
            self.tr("合成视频前缀"),
            self.tr("合成后的视频文件名格式：{0}原文件名.mp4，留空则不加前缀").format(
                "【前缀】"
            ),
            self.tr("妙妙"),
            self.saveGroup,
        )

        # 个性化配置卡片
        self.cacheEnabledCard = SwitchSettingCard(
            FIF.HISTORY,
            self.tr("启用缓存"),
            self.tr("相同配置下会复用之前的 ASR 和 LLM 结果；关闭缓存后每次重新生成"),
            cfg.cache_enabled,
            self.personalGroup,
        )

        self.clearCacheCard = PushSettingCard(
            self.tr("清空缓存"),
            FIF.DELETE,
            self.tr("清空结果缓存"),
            self.tr("删除已缓存的 ASR / 翻译结果，下次生成将重新计算"),
            self.personalGroup,
        )
        self.themeCard = OptionsSettingCard(
            cfg.themeMode,
            FIF.BRUSH,
            self.tr("应用主题"),
            self.tr("更改应用程序的外观"),
            texts=[self.tr("浅色"), self.tr("深色"), self.tr("使用系统设置")],
            parent=self.personalGroup,
        )
        self.themeColorCard = CustomColorSettingCard(
            cfg.themeColor,
            FIF.PALETTE,
            self.tr("主题颜色"),
            self.tr("更改应用程序的主题颜色"),
            self.personalGroup,
        )
        self.zoomCard = OptionsSettingCard(
            cfg.dpiScale,
            FIF.ZOOM,
            self.tr("界面缩放"),
            self.tr("更改小部件和字体的大小"),
            texts=["100%", "125%", "150%", "175%", "200%", self.tr("使用系统设置")],
            parent=self.personalGroup,
        )
        self.languageCard = ComboBoxSettingCard(
            cfg.language,
            FIF.LANGUAGE,
            self.tr("语言"),
            self.tr("设置您偏好的界面语言"),
            texts=["简体中文", "繁體中文", "English", self.tr("使用系统设置")],
            parent=self.personalGroup,
        )

        # 激活与授权卡片
        self.activationCard = PushSettingCard(
            self.tr("管理"),
            FIF.CERTIFICATE,
            self.tr("激活与授权"),
            self.tr("查看激活状态、输入激活码或购买激活码"),
            self.aboutGroup,
        )

        # 配置向导入口卡片：首次配置完成后任务页入口会隐藏，
        # 想重新走一遍向导时从这里随时可再进入（不依赖完成标记）。
        self.setupWizardCard = PushSettingCard(
            self.tr("打开"),
            FIF.SETTING,
            self.tr("配置向导"),
            self.tr("重新运行首次配置向导：转录组件、翻译服务、字幕样式"),
            self.aboutGroup,
        )

        # 关于卡片
        # 上游开源信息：依 GPL-3.0，这张「关于」卡是界面上唯一可见的
        # 开源声明载体（兼版本号展示），请勿删除。
        self.aboutCard = PrimaryPushSettingCard(
            self.tr("开源声明"),
            FIF.INFO,
            self.tr("关于"),
            f"© {YEAR} {DISPLAY_NAME} · "
            + self.tr("基于")
            + f" {UPSTREAM_NAME}（{LICENSE_NAME}）· "
            + self.tr("版本")
            + f" {VERSION}",
            self.aboutGroup,
        )

        # 添加卡片到对应的组
        self.translateGroup.addSettingCard(self.subtitleCorrectCard)
        self.translateGroup.addSettingCard(self.subtitleTranslateCard)
        self.translateGroup.addSettingCard(self.targetLanguageCard)

        self.subtitleGroup.addSettingCard(self.subtitleStyleCard)
        self.subtitleGroup.addSettingCard(self.subtitleLayoutCard)
        self.subtitleGroup.addSettingCard(self.needVideoCard)
        self.subtitleGroup.addSettingCard(self.softSubtitleCard)
        self.subtitleGroup.addSettingCard(self.videoQualityCard)

        self.saveGroup.addSettingCard(self.savePathCard)
        self.saveGroup.addSettingCard(self.openWorkDirCard)
        self.saveGroup.addSettingCard(self.outputPrefixCard)
        self.saveGroup.addSettingCard(self.cacheEnabledCard)
        self.saveGroup.addSettingCard(self.clearCacheCard)

        self.personalGroup.addSettingCard(self.themeCard)
        self.personalGroup.addSettingCard(self.themeColorCard)
        self.personalGroup.addSettingCard(self.zoomCard)
        self.personalGroup.addSettingCard(self.languageCard)

        self.aboutGroup.addSettingCard(self.setupWizardCard)
        self.aboutGroup.addSettingCard(self.activationCard)
        self.aboutGroup.addSettingCard(self.aboutCard)

    def __createLLMServiceCards(self):
        """创建LLM服务相关的配置卡片"""
        # 服务选择卡片
        self.llmServiceCard = ComboBoxSettingCard(
            cfg.llm_service,
            FIF.ROBOT,
            self.tr("LLM 提供商"),
            self.tr("选择大模型提供商，用于语义断句、优化、翻译"),
            texts=[service.value for service in cfg.llm_service.validator.options],  # type: ignore
            parent=self.llmGroup,
        )
        self.llmServiceCard.comboBox.setMinimumWidth(150)

        # 定义每个服务的配置
        service_configs = {
            LLMServiceEnum.OPENAI: {
                "prefix": "openai",
                "api_key_cfg": cfg.openai_api_key,
                "api_base_cfg": cfg.openai_api_base,
                "model_cfg": cfg.openai_model,
                "default_base": "https://api.openai.com/v1",
                "default_models": [
                    "gemini-2.5-pro",
                    "gpt-5",
                    "claude-sonnet-4-5-20250929",
                    "gemini-2.5-flash",
                    "claude-haiku-4-5-20251001",
                ],
            },
            LLMServiceEnum.SILICON_CLOUD: {
                "prefix": "silicon_cloud",
                "api_key_cfg": cfg.silicon_cloud_api_key,
                "api_base_cfg": cfg.silicon_cloud_api_base,
                "model_cfg": cfg.silicon_cloud_model,
                "default_base": "https://api.siliconflow.cn/v1",
                "default_models": [
                    "moonshotai/Kimi-K2-Instruct-0905",
                    "deepseek-ai/DeepSeek-V3",
                ],
            },
            LLMServiceEnum.DEEPSEEK: {
                "prefix": "deepseek",
                "api_key_cfg": cfg.deepseek_api_key,
                "api_base_cfg": cfg.deepseek_api_base,
                "model_cfg": cfg.deepseek_model,
                "default_base": "https://api.deepseek.com/v1",
                "default_models": ["deepseek-chat", "deepseek-reasoner"],
            },
            LLMServiceEnum.OLLAMA: {
                "prefix": "ollama",
                "api_key_cfg": cfg.ollama_api_key,
                "api_base_cfg": cfg.ollama_api_base,
                "model_cfg": cfg.ollama_model,
                "default_base": "http://localhost:11434/v1",
                "default_models": ["qwen3:8b"],
            },
            LLMServiceEnum.LM_STUDIO: {
                "prefix": "LM Studio",
                "api_key_cfg": cfg.lm_studio_api_key,
                "api_base_cfg": cfg.lm_studio_api_base,
                "model_cfg": cfg.lm_studio_model,
                "default_base": "http://localhost:1234/v1",
                "default_models": ["qwen3:8b"],
            },
            LLMServiceEnum.GEMINI: {
                "prefix": "gemini",
                "api_key_cfg": cfg.gemini_api_key,
                "api_base_cfg": cfg.gemini_api_base,
                "model_cfg": cfg.gemini_model,
                "default_base": "https://generativelanguage.googleapis.com/v1beta/openai/",
                "default_models": [
                    "gemini-2.5-pro",
                    "gemini-2.5-flash",
                    "gemini-2.0-flash-lite",
                ],
            },
            LLMServiceEnum.CHATGLM: {
                "prefix": "chatglm",
                "api_key_cfg": cfg.chatglm_api_key,
                "api_base_cfg": cfg.chatglm_api_base,
                "model_cfg": cfg.chatglm_model,
                "default_base": "https://open.bigmodel.cn/api/paas/v4",
                "default_models": ["glm-4-plus", "glm-4-air-250414", "glm-4-flash"],
            },
        }

        # 创建服务配置映射
        self.llm_service_configs = {}

        # 为每个服务创建配置卡片
        for service, config in service_configs.items():
            prefix = config["prefix"]

            # 创建API Key卡片
            api_key_card = LineEditSettingCard(
                config["api_key_cfg"],
                FIF.FINGERPRINT,
                self.tr("API Key"),
                self.tr(f"输入您的 {service.value} API Key"),
                "sk-" if service != LLMServiceEnum.OLLAMA else "",
                self.llmGroup,
                password=True,
            )
            setattr(self, f"{prefix}_api_key_card", api_key_card)

            # 创建Base URL卡片
            api_base_card = LineEditSettingCard(
                config["api_base_cfg"],
                FIF.LINK,
                self.tr("Base URL"),
                self.tr(f"输入 {service.value} Base URL"),
                config["default_base"],
                self.llmGroup,
            )
            setattr(self, f"{prefix}_api_base_card", api_base_card)

            # 设置只读状态：只有 OpenAI、Ollama、LM Studio 可以编辑 Base URL
            if service not in [
                LLMServiceEnum.OPENAI,
                LLMServiceEnum.OLLAMA,
                LLMServiceEnum.LM_STUDIO,
            ]:
                api_base_card.lineEdit.setReadOnly(True)

            # 创建模型选择卡片
            model_card = EditComboBoxSettingCard(
                config["model_cfg"],
                FIF.ROBOT,  # type: ignore
                self.tr("模型"),
                self.tr(f"选择 {service.value} 模型"),
                config["default_models"],
                self.llmGroup,
            )
            setattr(self, f"{prefix}_model_card", model_card)

            # 存储服务配置
            cards = [api_key_card, api_base_card, model_card]

            self.llm_service_configs[service] = {
                "cards": cards,
                "api_base": api_base_card,
                "api_key": api_key_card,
                "model": model_card,
            }

        # 创建检查连接卡片
        self.checkLLMConnectionCard = PushSettingCard(
            self.tr("检查连接"),
            FIF.LINK,
            self.tr("检查 LLM 连接"),
            self.tr("点击检查 API 连接是否正常，并获取模型列表"),
            self.llmGroup,
        )

        # 网络代理开关：关闭 = 全部直连；开启 = 自动检测本机代理
        self.llmProxyCard = SwitchSettingCard(
            FIF.GLOBE,
            self.tr("网络代理"),
            self.tr("如无法直接连接请开启代理，开启后会自动检测本机使用的代理并使用"),
            configItem=cfg.llm_proxy_enabled,
            parent=self.llmGroup,
        )

        # 手动代理地址：留空自动检测，填写后优先使用
        self.llmProxyUrlCard = LineEditSettingCard(
            cfg.llm_proxy_url,
            FIF.GLOBE,
            self.tr("代理地址（可选）"),
            self.tr("手动填写代理地址，如 http://127.0.0.1:7890，留空则自动检测"),
            "http://127.0.0.1:7890",
            self.llmGroup,
        )

        # 初始化显示状态
        self.__onLLMServiceChanged(self.llmServiceCard.comboBox.currentText())

    def __createASRServiceCards(self):
        """创建 Whisper API 配置卡片"""
        # 转录配置卡片
        self.transcribeModelCard = ComboBoxSettingCard(
            cfg.transcribe_model,
            FIF.MICROPHONE,
            self.tr("转录模型"),
            self.tr("语音转换文字要使用的语音识别服务"),
            texts=[model.value for model in cfg.transcribe_model.validator.options],  # type: ignore
            parent=self.transcribeGroup,
        )
        self.transcribeModelCard.comboBox.setMinimumWidth(150)

        # FasterWhisper 模型选择
        self.fasterWhisperModelCard = ComboBoxSettingCard(
            cfg.faster_whisper_model,
            FIF.ROBOT,
            self.tr("FasterWhisper 模型"),
            self.tr("选择 FasterWhisper 模型版本"),
            texts=[model.value for model in cfg.faster_whisper_model.validator.options],  # type: ignore
            parent=self.transcribeGroup,
        )
        self.fasterWhisperModelCard.comboBox.setMinimumWidth(150)

        # FasterWhisper 运行设备
        self.fasterWhisperDeviceCard = ComboBoxSettingCard(
            cfg.faster_whisper_device,
            FIF.SPEED_HIGH,
            self.tr("运行设备"),
            self.tr("选择运行设备（cuda 优先，无 GPU 自动回退 cpu）"),
            texts=["cuda", "cpu"],
            parent=self.transcribeGroup,
        )
        self.fasterWhisperDeviceCard.comboBox.setMinimumWidth(150)

        # API Base URL
        self.whisperApiBaseCard = LineEditSettingCard(
            cfg.whisper_api_base,
            FIF.LINK,
            self.tr("Whisper API Base URL"),
            self.tr("输入 Whisper API Base URL"),
            "https://api.openai.com/v1",
            self.transcribeGroup,
        )

        # API Key
        self.whisperApiKeyCard = LineEditSettingCard(
            cfg.whisper_api_key,
            FIF.FINGERPRINT,
            self.tr("Whisper API Key"),
            self.tr("输入 Whisper API Key"),
            "sk-",
            self.transcribeGroup,
            password=True,
        )

        # 模型选择
        self.whisperApiModelCard = EditComboBoxSettingCard(
            cfg.whisper_api_model,
            FIF.ROBOT,  # type: ignore
            self.tr("Whisper 模型"),
            self.tr("选择 Whisper 模型"),
            [
                "whisper-1",
                "whisper-large-v3-turbo",
            ],
            self.transcribeGroup,
        )

        # 测试连接按钮
        self.checkWhisperConnectionCard = PushSettingCard(
            self.tr("测试 Whisper 连接"),
            FIF.CONNECT,
            self.tr("测试 Whisper API 连接"),
            self.tr("点击测试 API 连接是否正常"),
            self.transcribeGroup,
        )

        # ========== 高级参数区域 ==========
        self.advancedParamsLabel = QLabel(self.tr("高级参数"), self.transcribeGroup)
        self.advancedParamsLabel.setStyleSheet("font-weight: bold; color: #888; margin-top: 10px;")

        # VAD 过滤
        self.fasterWhisperVadFilterCard = SwitchSettingCard(
            FIF.FILTER,
            self.tr("VAD 语音活动检测"),
            self.tr("开启后自动过滤非语音片段，提高断句准确性"),
            cfg.faster_whisper_vad_filter,
            self.transcribeGroup,
        )

        # VAD 阈值（0-1 浮点，RangeSettingCard 仅支持整数滑条，改用小数输入框）
        self.fasterWhisperVadThresholdCard = DoubleSpinBoxSettingCard(
            cfg.faster_whisper_vad_threshold,
            FIF.VOLUME,
            self.tr("VAD 阈值"),
            self.tr("语音检测灵敏度（0-1，越大越严格，建议 0.3-0.5）"),
            minimum=0.00,
            maximum=1.00,
            decimals=2,
            step=0.05,
            parent=self.transcribeGroup,
        )

        # VAD 方法
        self.fasterWhisperVadMethodCard = ComboBoxSettingCard(
            cfg.faster_whisper_vad_method,
            FIF.APPLICATION,
            self.tr("VAD 方法"),
            self.tr(
                "检测人声的模型版本：silero 系列通用推荐（v5 最新最准），"
                "pyannote 适合多人对话但较慢，webrtc/auditok 简单但粗糙"
            ),
            texts=[method.value for method in cfg.faster_whisper_vad_method.validator.options],  # type: ignore
            parent=self.transcribeGroup,
        )
        self.fasterWhisperVadMethodCard.comboBox.setMinimumWidth(150)

        # 人声分离
        self.fasterWhisperFfMdxKim2Card = SwitchSettingCard(
            FIF.MUSIC,
            self.tr("人声分离"),
            self.tr("开启后提取人声再转录（仅 faster-whisper-xxl 支持，耗时显著增加）"),
            cfg.faster_whisper_ff_mdx_kim2,
            self.transcribeGroup,
        )

        # 初始提示词
        self.fasterWhisperPromptCard = LineEditSettingCard(
            cfg.faster_whisper_prompt,
            FIF.EDIT,
            self.tr("初始提示词"),
            self.tr(
                "只填名词/术语，逗号分隔（如：游戏解说, 吕布, GPU），"
                "别写完整句子——乱写会让模型顺着编造内容出错"
            ),
            "示例：游戏解说, 关键词: 吕布, 貂蝉, GPU",
            self.transcribeGroup,
        )

        # 语义断句开关
        self.needSplitCard = SwitchSettingCard(
            FIF.CUT,
            self.tr("语义断句"),
            self.tr("按语义重新断句字幕并生成词级时间戳（使用 AI，耗时增加）"),
            cfg.need_split,
            self.transcribeGroup,
        )

        # 中文最大字数
        self.maxWordCountCjkCard = RangeSpinBoxSettingCard(
            cfg.max_word_count_cjk,
            FIF.FONT,
            self.tr("中文最大字数"),
            self.tr("每段中文字幕最大字符数，横屏生效上限（建议 18-28）"),
            parent=self.transcribeGroup,
        )

        # 竖屏最大字数：单独控制竖屏视频断句上限
        self.maxWordCountCjkPortraitCard = RangeSpinBoxSettingCard(
            cfg.max_word_count_cjk_portrait,
            FIF.FONT,
            self.tr("竖屏最大字数"),
            self.tr("竖屏视频每段最大字符数；0 = 自动按画面宽度与字号计算，>0 则按此限制（不会超过一行实际可容纳字数）"),
            parent=self.transcribeGroup,
        )

        # 英文最大单词数
        self.maxWordCountEnglishCard = RangeSpinBoxSettingCard(
            cfg.max_word_count_english,
            FIF.FONT,
            self.tr("英文最大单词数"),
            self.tr("每段英文字幕最大单词数（建议 12-20）"),
            parent=self.transcribeGroup,
        )

        # 默认隐藏 Whisper API 配置卡片（仅在选择 Whisper API 时显示）
        self.whisperApiBaseCard.setVisible(False)
        self.whisperApiKeyCard.setVisible(False)
        self.whisperApiModelCard.setVisible(False)
        self.checkWhisperConnectionCard.setVisible(False)

    def __createTranslateServiceCards(self):
        """创建翻译服务相关的配置卡片"""
        # 各服务的可用性标注(2026-10 实测: 微软免费通道被关闭需自备 Azure 密钥;
        # 谷歌国内需代理; 百度/腾讯国内直连免费额度)
        service_labels = {
            "LLM 大模型翻译": "LLM 大模型翻译（推荐）",
            "腾讯翻译": "腾讯翻译（国内直连·免费500万字/月）",
            "百度翻译": "百度翻译（国内直连·免费不限量）",
            "微软翻译": "微软翻译（需 Azure 密钥）",
            "谷歌翻译": "谷歌翻译（需开代理）",
            "DeepLx 翻译": "DeepLx 翻译（需自建后端）",
        }

        # 翻译服务选择卡片
        self.translatorServiceCard = ComboBoxSettingCard(
            cfg.translator_service,
            FIF.ROBOT,
            self.tr("翻译服务"),
            self.tr(
                "推荐 LLM 大模型翻译；谷歌翻译需开启代理，"
                "微软翻译需填入 Azure 翻译密钥(免费层每月200万字符)"
            ),
            texts=[
                service_labels.get(service.value, service.value)
                for service in cfg.translator_service.validator.options  # type: ignore
            ],
            parent=self.translate_serviceGroup,
        )
        self.translatorServiceCard.comboBox.setMinimumWidth(150)

        # 测试翻译连接: 用当前选中服务实际翻译一句测试文本
        self.checkTranslatorConnectionCard = PushSettingCard(
            self.tr("测试翻译"),
            FIF.CONNECT,
            self.tr("测试翻译连接"),
            self.tr("用当前选中的翻译服务实际翻译一句测试文本，验证配置是否可用"),
            self.translate_serviceGroup,
        )

        # 反思翻译开关
        self.needReflectTranslateCard = SwitchSettingCard(
            FIF.EDIT,
            self.tr("需要反思翻译"),
            self.tr("启用反思翻译可以提高翻译质量，但耗费更多时间和token"),
            cfg.need_reflect_translate,
            self.translate_serviceGroup,
        )

        # DeepLx端点配置
        self.deeplxEndpointCard = LineEditSettingCard(
            cfg.deeplx_endpoint,
            FIF.LINK,
            self.tr("DeepLx 后端"),
            self.tr("输入 DeepLx 的后端地址(开启deeplx翻译时必填)"),
            "https://api.deeplx.org/translate",
            self.translate_serviceGroup,
        )

        # 微软翻译(Azure 官方 API)配置: 免费匿名通道已被微软关闭,
        # 填入 Azure「翻译器」资源密钥(免费层每月 200 万字符)后可用
        self.bingApiBaseCard = LineEditSettingCard(
            cfg.bing_api_base,
            FIF.GLOBE,
            self.tr("微软翻译接口"),
            self.tr("Azure 官方端点，一般不用改；第三方兼容网关可替换"),
            "https://api.cognitive.microsofttranslator.com",
            self.translate_serviceGroup,
        )
        self.bingApiKeyCard = LineEditSettingCard(
            cfg.bing_api_key,
            FIF.VPN,
            self.tr("微软翻译密钥"),
            self.tr("Azure「翻译器」资源的密钥，免费层每月 200 万字符"),
            "",
            self.translate_serviceGroup,
            password=True,
        )
        self.bingRegionCard = LineEditSettingCard(
            cfg.bing_api_region,
            FIF.IOT,
            self.tr("微软翻译区域"),
            self.tr("Azure 资源区域(如 eastasia)，全球资源留空即可"),
            "",
            self.translate_serviceGroup,
        )

        # 百度翻译开放平台配置: 国内直连, 标准版免费不限量(QPS=1),
        # 个人认证升高级版 QPS=10(每月 200 万字符免费, 超出自动计费)
        self.baiduRegisterCard = HyperlinkCard(
            "https://fanyi-api.baidu.com/",
            self.tr("前往注册"),
            FIF.LINK,
            self.tr("百度翻译开放平台"),
            self.tr(
                "注册后创建「通用翻译」应用获取 AppID 和密钥。"
                "仅需手机号验证，无需实名。标准版免费不限量(QPS=1 速度较慢)、"
                "不会额外扣费；个人认证升高级版 QPS=10，"
                "每月 200 万字符免费，超出部分将自动计费(49 元/百万字符)"
            ),
            self.translate_serviceGroup,
        )
        self.baiduAppIdCard = LineEditSettingCard(
            cfg.baidu_app_id,
            FIF.CLOUD,
            self.tr("百度翻译 AppID"),
            self.tr("百度翻译开放平台控制台的应用详情里查看"),
            "",
            self.translate_serviceGroup,
        )
        self.baiduSecretKeyCard = LineEditSettingCard(
            cfg.baidu_secret_key,
            FIF.FINGERPRINT,
            self.tr("百度翻译密钥"),
            self.tr("与 AppID 成对获取"),
            "",
            self.translate_serviceGroup,
            password=True,
        )

        # 腾讯云机器翻译配置: 国内直连, 免费额度 500 万字符/月,
        # 超出默认自动按量后付费扣费 —— 必须明确告知
        self.tencentRegisterCard = HyperlinkCard(
            "https://console.cloud.tencent.com/cam/capi",
            self.tr("前往获取"),
            FIF.LINK,
            self.tr("腾讯云 API 密钥"),
            self.tr(
                "开通「机器翻译」服务后在此获取 SecretId/SecretKey。"
                "每月免费 500 万字符；超出部分将自动按量扣费，"
                "请留意用量或在控制台关闭后付费"
            ),
            self.translate_serviceGroup,
        )
        self.tencentSecretIdCard = LineEditSettingCard(
            cfg.tencent_secret_id,
            FIF.PEOPLE,
            self.tr("腾讯翻译 SecretId"),
            self.tr("API 密钥管理页的 SecretId"),
            "",
            self.translate_serviceGroup,
        )
        self.tencentSecretKeyCard = LineEditSettingCard(
            cfg.tencent_secret_key,
            FIF.CERTIFICATE,
            self.tr("腾讯翻译 SecretKey"),
            self.tr("API 密钥管理页的 SecretKey，与 SecretId 成对"),
            "",
            self.translate_serviceGroup,
            password=True,
        )

        # 批处理大小配置
        self.batchSizeCard = RangeSpinBoxSettingCard(
            cfg.batch_size,
            FIF.ALIGNMENT,
            self.tr("批处理大小"),
            self.tr("每批处理字幕的数量，建议为 10 的倍数"),
            parent=self.translate_serviceGroup,
        )

        # 线程数配置
        self.threadNumCard = RangeSpinBoxSettingCard(
            cfg.thread_num,
            FIF.SPEED_HIGH,
            self.tr("线程数"),
            self.tr(
                "请求并行处理的数量，模型服务商允许的情况下建议尽可能大，数值越大速度越快"
            ),
            parent=self.translate_serviceGroup,
        )

        # 添加卡片到翻译服务组
        self.translate_serviceGroup.addSettingCard(self.translatorServiceCard)
        self.translate_serviceGroup.addSettingCard(self.checkTranslatorConnectionCard)
        self.translate_serviceGroup.addSettingCard(self.needReflectTranslateCard)
        self.translate_serviceGroup.addSettingCard(self.deeplxEndpointCard)
        self.translate_serviceGroup.addSettingCard(self.bingApiBaseCard)
        self.translate_serviceGroup.addSettingCard(self.bingApiKeyCard)
        self.translate_serviceGroup.addSettingCard(self.bingRegionCard)
        self.translate_serviceGroup.addSettingCard(self.baiduRegisterCard)
        self.translate_serviceGroup.addSettingCard(self.baiduAppIdCard)
        self.translate_serviceGroup.addSettingCard(self.baiduSecretKeyCard)
        self.translate_serviceGroup.addSettingCard(self.tencentRegisterCard)
        self.translate_serviceGroup.addSettingCard(self.tencentSecretIdCard)
        self.translate_serviceGroup.addSettingCard(self.tencentSecretKeyCard)
        self.translate_serviceGroup.addSettingCard(self.batchSizeCard)
        self.translate_serviceGroup.addSettingCard(self.threadNumCard)

        # 初始化显示状态
        self.__onTranslatorServiceChanged(
            self.translatorServiceCard.comboBox.currentText()
        )

    def __initWidget(self):
        self.resize(1000, 800)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # type: ignore
        self.setViewportMargins(0, 80, 0, 20)
        self.setWidget(self.scrollWidget)
        self.setWidgetResizable(True)
        self.setObjectName("settingInterface")

        # 初始化样式表
        self.scrollWidget.setObjectName("scrollWidget")
        self.settingLabel.setObjectName("settingLabel")

        # 初始化转录模型配置卡片的显示状态
        self.__onTranscribeModelChanged(self.transcribeModelCard.comboBox.currentText())

        # 初始化翻译服务配置卡片的显示状态
        self.__onTranslatorServiceChanged(
            self.translatorServiceCard.comboBox.currentText()
        )

        self.setStyleSheet(
            """
            SettingInterface, #scrollWidget {
                background-color: transparent;
            }
            QScrollArea {
                border: none;
                background-color: transparent;
            }
            QLabel#settingLabel {
                font: 33px 'Microsoft YaHei';
                background-color: transparent;
                color: white;
            }
        """
        )

    def __initLayout(self):
        """初始化布局"""
        self.settingLabel.move(36, 30)

        # 添加转录配置卡片
        self.transcribeGroup.addSettingCard(self.transcribeModelCard)
        # FasterWhisper 模型与设备
        self.transcribeGroup.addSettingCard(self.fasterWhisperModelCard)
        self.transcribeGroup.addSettingCard(self.fasterWhisperDeviceCard)
        # ========== 高级参数区域 ==========
        self.transcribeGroup.addSettingCard(self.advancedParamsLabel)
        self.transcribeGroup.addSettingCard(self.fasterWhisperVadFilterCard)
        self.transcribeGroup.addSettingCard(self.fasterWhisperVadThresholdCard)
        self.transcribeGroup.addSettingCard(self.fasterWhisperVadMethodCard)
        self.transcribeGroup.addSettingCard(self.fasterWhisperFfMdxKim2Card)
        self.transcribeGroup.addSettingCard(self.fasterWhisperPromptCard)
        self.transcribeGroup.addSettingCard(self.needSplitCard)
        self.transcribeGroup.addSettingCard(self.maxWordCountCjkCard)
        self.transcribeGroup.addSettingCard(self.maxWordCountCjkPortraitCard)
        self.transcribeGroup.addSettingCard(self.maxWordCountEnglishCard)
        # 添加 Whisper API 配置卡片
        self.transcribeGroup.addSettingCard(self.whisperApiBaseCard)
        self.transcribeGroup.addSettingCard(self.whisperApiKeyCard)
        self.transcribeGroup.addSettingCard(self.whisperApiModelCard)
        self.transcribeGroup.addSettingCard(self.checkWhisperConnectionCard)

        # 添加LLM配置卡片
        self.llmGroup.addSettingCard(self.llmServiceCard)
        for config in self.llm_service_configs.values():
            for card in config["cards"]:
                self.llmGroup.addSettingCard(card)
        self.llmGroup.addSettingCard(self.checkLLMConnectionCard)
        self.llmGroup.addSettingCard(self.llmProxyCard)
        self.llmGroup.addSettingCard(self.llmProxyUrlCard)

        # 将所有组添加到布局
        self.expandLayout.setSpacing(28)
        self.expandLayout.setContentsMargins(36, 10, 36, 0)
        self.expandLayout.addWidget(self.transcribeGroup)
        self.expandLayout.addWidget(self.llmGroup)
        self.expandLayout.addWidget(self.translate_serviceGroup)
        self.expandLayout.addWidget(self.translateGroup)
        self.expandLayout.addWidget(self.subtitleGroup)
        self.expandLayout.addWidget(self.saveGroup)
        self.expandLayout.addWidget(self.personalGroup)
        self.expandLayout.addWidget(self.aboutGroup)

    def __connectSignalToSlot(self):
        """连接信号与槽"""
        cfg.appRestartSig.connect(self.__showRestartTooltip)

        # LLM服务切换
        self.llmServiceCard.comboBox.currentTextChanged.connect(
            self.__onLLMServiceChanged
        )

        # 翻译服务切换
        self.translatorServiceCard.comboBox.currentTextChanged.connect(
            self.__onTranslatorServiceChanged
        )

        # 测试翻译连接
        self.checkTranslatorConnectionCard.clicked.connect(
            self.checkTranslatorConnection
        )

        # 转录模型切换
        self.transcribeModelCard.comboBox.currentTextChanged.connect(
            self.__onTranscribeModelChanged
        )

        # 检查 LLM 连接
        self.checkLLMConnectionCard.clicked.connect(self.checkLLMConnection)

        # 检查 Whisper 连接
        self.checkWhisperConnectionCard.clicked.connect(self.checkWhisperConnection)

        # 保存路径
        self.savePathCard.clicked.connect(self.__onsavePathCardClicked)
        self.openWorkDirCard.clicked.connect(self.__onOpenWorkDirClicked)

        # 字幕样式修改跳转
        self.subtitleStyleCard.linkButton.clicked.connect(
            lambda: self.window().switchTo(self.window().subtitleStyleInterface)  # type: ignore
        )
        self.subtitleLayoutCard.linkButton.clicked.connect(
            lambda: self.window().switchTo(self.window().subtitleStyleInterface)  # type: ignore
        )

        # 个性化
        self.cacheEnabledCard.checkedChanged.connect(self.__onCacheEnabledChanged)
        self.clearCacheCard.clicked.connect(self.__onClearCacheClicked)
        self.themeCard.optionChanged.connect(lambda ci: setTheme(cfg.get(ci)))
        self.themeColorCard.colorChanged.connect(setThemeColor)

        # 关于 → 开源声明
        self.aboutCard.clicked.connect(self.showOpenSourceNotice)

        # 激活与授权
        self.activationCard.clicked.connect(self.__onActivationCardClicked)

        # 配置向导（随时可重跑首次配置向导）
        self.setupWizardCard.clicked.connect(self.__onSetupWizardCardClicked)

        # 全局 signalBus
        self.transcribeModelCard.comboBox.currentTextChanged.connect(
            signalBus.transcription_model_changed
        )
        self.subtitleCorrectCard.checkedChanged.connect(
            signalBus.subtitle_optimization_changed
        )
        self.subtitleTranslateCard.checkedChanged.connect(
            signalBus.subtitle_translation_changed
        )
        self.targetLanguageCard.comboBox.currentTextChanged.connect(
            signalBus.target_language_changed
        )
        self.softSubtitleCard.checkedChanged.connect(signalBus.soft_subtitle_changed)
        self.needVideoCard.checkedChanged.connect(signalBus.need_video_changed)
        self.videoQualityCard.comboBox.currentTextChanged.connect(
            signalBus.video_quality_changed
        )

    def __showRestartTooltip(self):
        """显示重启提示"""
        InfoBar.success(
            self.tr("更新成功"),
            self.tr("配置将在重启后生效"),
            duration=INFOBAR_DURATION_SUCCESS,
            parent=self,
        )

    def __onsavePathCardClicked(self):
        """处理保存路径卡片点击事件"""
        folder = QFileDialog.getExistingDirectory(self, self.tr("选择文件夹"), "./")
        if not folder or cfg.get(cfg.work_dir) == folder:
            return
        cfg.set(cfg.work_dir, folder)
        self.savePathCard.setContent(folder)

    def __onOpenWorkDirClicked(self):
        """打开工作目录（转录/翻译字幕的保存位置）"""
        from pathlib import Path

        from videocaptioner.core.utils.platform_utils import open_folder

        work_dir = Path(str(cfg.get(cfg.work_dir)))
        work_dir.mkdir(parents=True, exist_ok=True)
        open_folder(str(work_dir))

    def __onCacheEnabledChanged(self, is_enabled: bool):
        """处理缓存开关变化"""
        if is_enabled:
            enable_cache()
            InfoBar.success(
                self.tr("缓存已启用"),
                self.tr("ASR、翻译等操作将优先使用缓存"),
                duration=INFOBAR_DURATION_SUCCESS,
                parent=self,
            )
        else:
            disable_cache()
            InfoBar.warning(
                self.tr("缓存已禁用"),
                self.tr("所有操作将重新生成，不使用缓存（建议开启缓存）"),
                duration=INFOBAR_DURATION_WARNING,
                parent=self,
            )

    def __onClearCacheClicked(self):
        """清空结果缓存（ASR / 翻译等）"""
        count = clear_all_caches()
        InfoBar.success(
            self.tr("缓存已清空"),
            self.tr("已清理 {0} 条缓存记录，下次生成将重新计算").format(count),
            duration=INFOBAR_DURATION_SUCCESS,
            parent=self,
        )

    def _current_llm_credentials(self):
        """当前所选 LLM 提供商的 (base_url, api_key, model)。

        与任务创建(task_factory)的映射保持一致。
        """
        mapping = {
            LLMServiceEnum.OPENAI: (
                cfg.openai_api_base,
                cfg.openai_api_key,
                cfg.openai_model,
            ),
            LLMServiceEnum.SILICON_CLOUD: (
                cfg.silicon_cloud_api_base,
                cfg.silicon_cloud_api_key,
                cfg.silicon_cloud_model,
            ),
            LLMServiceEnum.DEEPSEEK: (
                cfg.deepseek_api_base,
                cfg.deepseek_api_key,
                cfg.deepseek_model,
            ),
            LLMServiceEnum.OLLAMA: (
                cfg.ollama_api_base,
                cfg.ollama_api_key,
                cfg.ollama_model,
            ),
            LLMServiceEnum.LM_STUDIO: (
                cfg.lm_studio_api_base,
                cfg.lm_studio_api_key,
                cfg.lm_studio_model,
            ),
            LLMServiceEnum.GEMINI: (
                cfg.gemini_api_base,
                cfg.gemini_api_key,
                cfg.gemini_model,
            ),
            LLMServiceEnum.CHATGLM: (
                cfg.chatglm_api_base,
                cfg.chatglm_api_key,
                cfg.chatglm_model,
            ),
        }
        base_item, key_item, model_item = mapping.get(
            cfg.llm_service.value,
            (cfg.openai_api_base, cfg.openai_api_key, cfg.openai_model),
        )
        return (
            str(base_item.value or "").strip(),
            str(key_item.value or "").strip(),
            str(model_item.value or "").strip(),
        )

    def _current_llm_model_name(self) -> str:
        """当前所选 LLM 提供商的模型名（与任务创建时的映射一致）"""
        return self._current_llm_credentials()[2]

    def _build_translator_for_test(self, service, target):
        """按当前配置构建用于连接测试的翻译器。

        Returns:
            (translator, 预检错误消息)。translator 为 None 时错误消息必非空。
        """
        if service == TranslatorServiceEnum.OPENAI:
            base_url, api_key, model = self._current_llm_credentials()
            if not api_key:
                return (
                    None,
                    "请先在 LLM 配置里填写 API Key（翻译走当前所选 LLM 服务）",
                )
            # LLMTranslator 经全局 client 发请求, client 从环境变量读凭据;
            # 测试前必须写入, 否则报 "OPENAI_BASE_URL ... must be set"
            configure_llm(base_url, api_key)
            return (
                LLMTranslator(
                    thread_num=1,
                    batch_num=1,
                    target_language=target,
                    model=model,
                    custom_prompt="",
                    is_reflect=False,
                    update_callback=None,
                ),
                "",
            )
        if service == TranslatorServiceEnum.GOOGLE:
            return (
                GoogleTranslator(
                    thread_num=1,
                    batch_num=5,
                    target_language=target,
                    timeout=20,
                    update_callback=None,
                ),
                "",
            )
        if service == TranslatorServiceEnum.BING:
            base = str(cfg.bing_api_base.value or "").strip()
            key = str(cfg.bing_api_key.value or "").strip()
            if not key and base.rstrip("/") == "https://api.cognitive.microsofttranslator.com":
                # 免费匿名通道已被微软关闭: 无 Azure 密钥时必然失败
                return (
                    None,
                    "微软免费通道已被微软关闭，请先填入 Azure 翻译密钥"
                    "（或自定义兼容网关地址）",
                )
            return (
                BingTranslator(
                    thread_num=1,
                    batch_num=10,
                    target_language=target,
                    update_callback=None,
                    api_key=key,
                    api_base=base,
                    region=str(cfg.bing_api_region.value or "").strip(),
                ),
                "",
            )
        if service == TranslatorServiceEnum.BAIDU:
            app_id = str(cfg.baidu_app_id.value or "").strip()
            secret = str(cfg.baidu_secret_key.value or "").strip()
            if not app_id or not secret:
                return None, "请先填写百度翻译 AppID 和密钥"
            return (
                BaiduTranslator(
                    thread_num=1,
                    batch_num=15,
                    target_language=target,
                    update_callback=None,
                    app_id=app_id,
                    secret_key=secret,
                ),
                "",
            )
        if service == TranslatorServiceEnum.TENCENT:
            secret_id = str(cfg.tencent_secret_id.value or "").strip()
            secret_key = str(cfg.tencent_secret_key.value or "").strip()
            if not secret_id or not secret_key:
                return None, "请先填写腾讯翻译 SecretId 和 SecretKey"
            return (
                TencentTranslator(
                    thread_num=1,
                    batch_num=25,
                    target_language=target,
                    update_callback=None,
                    secret_id=secret_id,
                    secret_key=secret_key,
                ),
                "",
            )
        if service == TranslatorServiceEnum.DEEPLX:
            endpoint = str(cfg.deeplx_endpoint.value or "").strip()
            if not endpoint:
                return None, "请先填写 DeepLx 后端地址"
            os.environ["DEEPLX_ENDPOINT"] = endpoint
            return (
                DeepLXTranslator(
                    thread_num=1,
                    batch_num=5,
                    target_language=target,
                    timeout=20,
                    update_callback=None,
                ),
                "",
            )
        return None, f"不支持的翻译服务: {service.value}"

    def checkTranslatorConnection(self):
        """测试当前选中翻译服务的连接（实际翻译一句测试文本）"""
        # 保存并立即恢复滚动位置（防止按钮状态改变导致自动滚动）
        scroll_position = self.verticalScrollBar().value()

        service = cfg.translator_service.value
        target = cfg.target_language.value

        try:
            translator, precheck_error = self._build_translator_for_test(
                service, target
            )
        except Exception as e:
            translator, precheck_error = None, str(e)

        if translator is None:
            InfoBar.warning(
                self.tr("无法开始测试"),
                precheck_error,
                duration=INFOBAR_DURATION_ERROR,
                parent=self,
            )
            return

        self.checkTranslatorConnectionCard.button.setEnabled(False)
        self.checkTranslatorConnectionCard.button.setText(self.tr("正在翻译测试文本..."))
        self.verticalScrollBar().setValue(scroll_position)

        # 超时分级提示: 20s 改按钮文案(部分服务/LLM 首响应较慢),
        # 90s 警告可能网络不通(线程继续等, 迟到结果不再覆盖提示)
        self._translator_test_finished = False
        self._test_timeout_level = 0
        self._test_wait_timer = QTimer(self)
        self._test_wait_timer.setSingleShot(True)
        self._test_wait_timer.timeout.connect(self._on_test_wait_timeout)
        self._test_wait_timer.start(20000)

        # 退役上一次的测试线程：90s 超时放弃后线程可能仍在运行（LLM 通道
        # 超时可达 300s），直接覆盖引用会让 QThread 被 GC 销毁而崩溃
        old_thread = getattr(self, "translator_test_thread", None)
        if old_thread is not None:
            try:
                old_thread.test_done.disconnect(self.onTranslatorTestResult)
                old_thread.error.disconnect(self.onTranslatorTestResultError)
            except (TypeError, RuntimeError):
                pass
            if old_thread.isRunning():
                retired = getattr(self, "_retired_test_threads", None)
                if retired is None:
                    retired = self._retired_test_threads = []
                retired.append(old_thread)
                old_thread.finished.connect(
                    lambda t=old_thread: self._cleanup_retired_test_thread(t)
                )

        self.translator_test_thread = TranslatorTestThread(translator)
        self.translator_test_thread.test_done.connect(self.onTranslatorTestResult)
        self.translator_test_thread.error.connect(self.onTranslatorTestResultError)
        self.translator_test_thread.start()

    def _cleanup_retired_test_thread(self, thread):
        """退役测试线程结束后释放引用并销毁"""
        try:
            self._retired_test_threads.remove(thread)
        except (ValueError, AttributeError):
            pass
        thread.deleteLater()

    def _on_test_wait_timeout(self):
        """测试等待超时的两级提示"""
        if self._translator_test_finished:
            return
        self._test_timeout_level += 1
        if self._test_timeout_level == 1:
            self.checkTranslatorConnectionCard.button.setText(
                self.tr("仍在等待响应（部分服务较慢）...")
            )
            self._test_wait_timer.start(70000)  # 距首次共 90s
            return
        # 90s: 放弃等待展示警告(线程仍在跑, 迟到结果将被忽略)
        self._translator_test_finished = True
        self._restore_translator_test_button()
        InfoBar.warning(
            self.tr("等待响应超过 90 秒"),
            self.tr("可能是网络不通或服务无响应，请检查网络/代理后重试"),
            duration=INFOBAR_DURATION_WARNING,
            parent=self,
        )

    def _restore_translator_test_button(self):
        self.checkTranslatorConnectionCard.button.setEnabled(True)
        self.checkTranslatorConnectionCard.button.setText(self.tr("测试翻译"))

    def onTranslatorTestResult(self, translated_text):
        """翻译连接测试成功"""
        if self._translator_test_finished:
            return  # 已超时放弃, 忽略迟到结果
        self._translator_test_finished = True
        self._test_wait_timer.stop()
        self._restore_translator_test_button()
        InfoBar.success(
            self.tr("翻译连接正常"),
            self.tr(f"测试译文: {translated_text}"),
            duration=INFOBAR_DURATION_SUCCESS,
            parent=self,
        )

    def onTranslatorTestResultError(self, message):
        """翻译连接测试失败"""
        if self._translator_test_finished:
            return  # 已超时放弃, 忽略迟到结果
        self._translator_test_finished = True
        self._test_wait_timer.stop()
        self._restore_translator_test_button()
        InfoBar.error(
            self.tr("翻译连接测试失败"),
            message,
            duration=INFOBAR_DURATION_ERROR,
            parent=self,
        )

    def checkLLMConnection(self):
        """检查 LLM 连接"""
        # 保存当前滚动位置
        scroll_position = self.verticalScrollBar().value()

        # 获取当前选中的服务
        current_service = LLMServiceEnum(self.llmServiceCard.comboBox.currentText())

        # 获取服务配置
        service_config = self.llm_service_configs.get(current_service)
        if not service_config:
            return

        api_base = (
            service_config["api_base"].lineEdit.text()
            if service_config["api_base"]
            else ""
        )
        api_key = (
            service_config["api_key"].lineEdit.text()
            if service_config["api_key"]
            else ""
        )
        model = (
            service_config["model"].comboBox.currentText()
            if service_config["model"]
            else ""
        )

        # 禁用检查按钮，显示加载状态。
        # 本地模型（Ollama / LM Studio）首次调用会把模型加载进显存，
        # 耗时明显长于云端，提前说明避免用户以为卡住。
        self.checkLLMConnectionCard.button.setEnabled(False)
        self.checkLLMConnectionCard.button.setText(
            self.tr("正在检查（本地模型首次加载可能较慢）...")
            if is_local_base_url(api_base)
            else self.tr("正在检查...")
        )

        # 立即恢复滚动位置（防止按钮状态改变导致的自动滚动）
        self.verticalScrollBar().setValue(scroll_position)

        # 创建并启动线程
        self.connection_thread = LLMConnectionThread(api_base, api_key, model)
        # 连通结论先出（不必等模型列表），避免"已连上却迟迟不提示成功"
        self.connection_thread.connected.connect(self.onConnectionResult)
        # 模型列表后到，只负责刷新下拉框
        self.connection_thread.llm_check_finished.connect(self.onModelsFetched)
        self.connection_thread.error.connect(self.onConnectionCheckError)
        self.connection_thread.start()

    def onConnectionCheckError(self, message):
        """处理连接检查错误事件"""
        self.checkLLMConnectionCard.button.setEnabled(True)
        self.checkLLMConnectionCard.button.setText(self.tr("检查连接"))
        InfoBar.error(
            self.tr("LLM 连接测试错误"),
            message,
            duration=INFOBAR_DURATION_ERROR,
            parent=self,
        )

    def onConnectionResult(self, is_success, message):
        """连通结论先出：立即恢复按钮并提示成功/失败"""
        self.checkLLMConnectionCard.button.setEnabled(True)
        self.checkLLMConnectionCard.button.setText(self.tr("检查连接"))

        if not is_success:
            InfoBar.error(
                self.tr("LLM 连接测试错误"),
                message,
                duration=INFOBAR_DURATION_ERROR,
                parent=self,
            )
        else:
            InfoBar.success(
                self.tr("LLM 连接测试成功"),
                message,
                duration=INFOBAR_DURATION_SUCCESS,
                parent=self,
            )

    def onModelsFetched(self, is_success, message, models):
        """模型列表后到：刷新当前服务的模型下拉框"""
        if not models:
            return

        current_service = LLMServiceEnum(self.llmServiceCard.comboBox.currentText())
        service_config = self.llm_service_configs.get(current_service)
        if service_config and service_config["model"]:
            temp = service_config["model"].comboBox.currentText()
            service_config["model"].setItems(models)
            service_config["model"].comboBox.setCurrentText(temp)

        InfoBar.success(
            self.tr("获取模型列表成功:"),
            self.tr("一共") + str(len(models)) + self.tr("个模型"),
            duration=INFOBAR_DURATION_SUCCESS,
            parent=self,
        )

    def showOpenSourceNotice(self):
        """展示开源声明（GPL-3.0 合规要求）"""
        w = MessageBox(self.tr("开源声明"), self.tr(UPSTREAM_NOTICE), self.window())
        w.yesButton.setText(self.tr("访问上游项目"))
        w.cancelButton.setText(self.tr("关闭"))
        if w.exec():
            QDesktopServices.openUrl(QUrl(UPSTREAM_URL))

    def __onActivationCardClicked(self):
        """打开激活对话框并刷新卡片状态与主窗口标题"""
        from videocaptioner.ui.components.activation_dialog import ActivationDialog

        dlg = ActivationDialog(self.window())
        dlg.exec()
        self.__refreshActivationCard()
        w = self.window()
        if hasattr(w, "update_activation_title"):
            w.update_activation_title()

    def __onSetupWizardCardClicked(self):
        """从设置页重新进入首次配置向导（延迟导入，避免拖慢设置页构建）"""
        from videocaptioner.ui.components.FirstRunSetupWizard import (
            FirstRunSetupWizard,
        )

        wizard = FirstRunSetupWizard(self.window())
        if wizard.exec_setup():
            # 走完向导后同步任务页入口按钮的显隐
            w = self.window()
            home = getattr(w, "homeInterface", None)
            task_page = getattr(home, "task_creation_interface", None)
            if task_page is not None:
                task_page._refresh_setup_wizard_visibility()

    def __refreshActivationCard(self):
        """刷新激活卡片的描述文案"""
        from videocaptioner.core.activation import check_activation

        info = check_activation()
        self.activationCard.setContent(info.message or self.tr("未激活"))

    def __onLLMServiceChanged(self, service):
        """处理LLM服务切换事件"""
        current_service = LLMServiceEnum(service)

        # 隐藏所有卡片
        for config in self.llm_service_configs.values():
            for card in config["cards"]:
                card.setVisible(False)

        # 显示选中服务的卡片
        if current_service in self.llm_service_configs:
            for card in self.llm_service_configs[current_service]["cards"]:
                card.setVisible(True)

            # 为OLLAMA和LM_STUDIO设置默认API Key
            service_config = self.llm_service_configs[current_service]
            if current_service == LLMServiceEnum.OLLAMA and service_config["api_key"]:
                # 如果API Key为空，设置默认值"ollama"
                if not service_config["api_key"].lineEdit.text():
                    service_config["api_key"].lineEdit.setText("ollama")
            if (
                current_service == LLMServiceEnum.LM_STUDIO
                and service_config["api_key"]
            ):
                # 如果API Key为空，设置默认值 "lm-studio"
                if not service_config["api_key"].lineEdit.text():
                    service_config["api_key"].lineEdit.setText("lm-studio")

        # 更新布局
        self.llmGroup.adjustSize()
        self.expandLayout.update()

    def __onTranslatorServiceChanged(self, service):
        # 下拉框显示文字带可用性标注(如「微软翻译（需 Azure 密钥）」),
        # 按前缀解析回枚举值再比较
        if isinstance(service, str):
            service = next(
                (
                    s
                    for s in TranslatorServiceEnum
                    if service.startswith(s.value)
                ),
                None,
            )

        openai_cards = [
            self.needReflectTranslateCard,
            self.batchSizeCard,
        ]
        deeplx_cards = [self.deeplxEndpointCard]
        bing_cards = [self.bingApiBaseCard, self.bingApiKeyCard, self.bingRegionCard]
        baidu_cards = [
            self.baiduRegisterCard,
            self.baiduAppIdCard,
            self.baiduSecretKeyCard,
        ]
        tencent_cards = [
            self.tencentRegisterCard,
            self.tencentSecretIdCard,
            self.tencentSecretKeyCard,
        ]

        all_cards = openai_cards + deeplx_cards + bing_cards + baidu_cards + tencent_cards
        for card in all_cards:
            card.setVisible(False)

        # 根据选择的服务显示相应的配置卡片
        if service == TranslatorServiceEnum.DEEPLX:
            for card in deeplx_cards:
                card.setVisible(True)
        elif service == TranslatorServiceEnum.OPENAI:
            for card in openai_cards:
                card.setVisible(True)
        elif service == TranslatorServiceEnum.BING:
            for card in bing_cards:
                card.setVisible(True)
        elif service == TranslatorServiceEnum.BAIDU:
            for card in baidu_cards:
                card.setVisible(True)
        elif service == TranslatorServiceEnum.TENCENT:
            for card in tencent_cards:
                card.setVisible(True)

        # 更新布局
        self.translate_serviceGroup.adjustSize()
        self.expandLayout.update()

    def __onTranscribeModelChanged(self, model_name):
        """处理转录模型切换事件"""
        # Whisper API 配置卡片
        whisper_api_cards = [
            self.whisperApiBaseCard,
            self.whisperApiKeyCard,
            self.whisperApiModelCard,
            self.checkWhisperConnectionCard,
        ]

        # 根据选择的模型显示/隐藏 Whisper API 配置
        is_whisper_api = model_name == TranscribeModelEnum.WHISPER_API.value
        for card in whisper_api_cards:
            card.setVisible(is_whisper_api)

        # FasterWhisper 专属卡片：仅在选择 FasterWhisper 时显示
        faster_whisper_cards = [
            self.fasterWhisperModelCard,
            self.fasterWhisperDeviceCard,
            self.fasterWhisperVadFilterCard,
            self.fasterWhisperVadThresholdCard,
            self.fasterWhisperVadMethodCard,
            self.fasterWhisperFfMdxKim2Card,
            self.fasterWhisperPromptCard,
        ]
        is_faster_whisper = model_name == TranscribeModelEnum.FASTER_WHISPER.value
        for card in faster_whisper_cards:
            card.setVisible(is_faster_whisper)

        # 语义断句参数（needSplit / max_word_count）对所有 ASR 引擎都生效,
        # 保持始终可见, 不随模型切换隐藏。

        # 更新布局
        self.transcribeGroup.adjustSize()
        self.expandLayout.update()

    def checkWhisperConnection(self):
        """检查 Whisper API 连接"""
        # 保存当前滚动位置
        scroll_position = self.verticalScrollBar().value()

        # 获取配置
        base_url = self.whisperApiBaseCard.lineEdit.text().strip()
        api_key = self.whisperApiKeyCard.lineEdit.text().strip()
        model = self.whisperApiModelCard.comboBox.currentText().strip()

        # 验证必填字段
        if not base_url:
            InfoBar.warning(
                self.tr("配置不完整"),
                self.tr("请输入 Whisper API Base URL"),
                duration=INFOBAR_DURATION_ERROR,
                parent=self,
            )
            return

        if not api_key:
            InfoBar.warning(
                self.tr("配置不完整"),
                self.tr("请输入 Whisper API Key"),
                duration=INFOBAR_DURATION_ERROR,
                parent=self,
            )
            return

        if not model:
            InfoBar.warning(
                self.tr("配置不完整"),
                self.tr("请输入 Whisper 模型名称"),
                duration=INFOBAR_DURATION_ERROR,
                parent=self,
            )
            return

        # 禁用按钮，显示加载状态
        self.checkWhisperConnectionCard.button.setEnabled(False)
        self.checkWhisperConnectionCard.button.setText(self.tr("正在测试..."))

        # 立即恢复滚动位置（防止按钮状态改变导致的自动滚动）
        self.verticalScrollBar().setValue(scroll_position)

        # 创建并启动测试线程
        self.whisper_connection_thread = WhisperConnectionThread(
            base_url, api_key, model
        )
        self.whisper_connection_thread.check_finished.connect(
            self.onWhisperConnectionCheckFinished
        )
        self.whisper_connection_thread.error.connect(self.onWhisperConnectionCheckError)
        self.whisper_connection_thread.start()

    def onWhisperConnectionCheckFinished(self, success, result):
        """处理 Whisper 连接检查完成事件"""
        # 恢复按钮状态
        self.checkWhisperConnectionCard.button.setEnabled(True)
        self.checkWhisperConnectionCard.button.setText(self.tr("测试 Whisper 连接"))

        if success:
            InfoBar.success(
                self.tr("连接成功"),
                self.tr("Whisper API 连接成功！\n转录结果:") + result,
                duration=INFOBAR_DURATION_SUCCESS,
                parent=self,
            )
        else:
            InfoBar.error(
                self.tr("连接失败"),
                self.tr(f"Whisper API 连接失败！\n{result}"),
                duration=INFOBAR_DURATION_ERROR,
                parent=self,
            )

    def onWhisperConnectionCheckError(self, message):
        """处理 Whisper 连接检查错误事件"""
        # 恢复按钮状态
        self.checkWhisperConnectionCard.button.setEnabled(True)
        self.checkWhisperConnectionCard.button.setText(self.tr("测试 Whisper 连接"))

        InfoBar.error(
            self.tr("测试错误"),
            message,
            duration=INFOBAR_DURATION_ERROR,
            parent=self,
        )


class WhisperConnectionThread(QThread):
    """Whisper API 连接测试线程"""

    check_finished = pyqtSignal(bool, str)
    error = pyqtSignal(str)

    def __init__(self, base_url, api_key, model):
        super().__init__()
        self.base_url = base_url
        self.api_key = api_key
        self.model = model

    def run(self):
        """执行连接测试"""
        try:
            success, result = check_whisper_connection(
                self.base_url, self.api_key, self.model
            )
            self.check_finished.emit(success, result)
        except Exception as e:
            self.error.emit(str(e))


class LLMConnectionThread(QThread):
    # 连通结果（先出，不必等模型列表拉完）
    connected = pyqtSignal(bool, str)
    # 兼容原有出口：连通结果 + 模型列表
    llm_check_finished = pyqtSignal(bool, str, list)
    error = pyqtSignal(str)

    def __init__(self, api_base, api_key, model):
        super().__init__()
        self.api_base = api_base
        self.api_key = api_key
        self.model = model

    def run(self):
        """检查 LLM 连接并获取模型列表。

        两者**并发**执行。原实现是串行（先测连通、再拉列表），"成功"
        提示必须等两个请求都跑完才出现；若目标服务的 /models 较慢，
        就会表现为"明明已经连上，却迟迟不提示成功"。
        并发后总耗时 ≈ max(两者)，且连通结论通过 connected 立即上屏。
        """
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                f_check = pool.submit(
                    check_llm_connection, self.api_base, self.api_key, self.model
                )
                f_models = pool.submit(
                    get_available_models, self.api_base, self.api_key
                )

                is_success, message = f_check.result()
                # 连通结论先出，UI 立即反馈
                self.connected.emit(is_success, message)

                try:
                    models = f_models.result()
                except Exception:
                    models = []

            self.llm_check_finished.emit(is_success, message, models)
        except Exception as e:
            self.error.emit(str(e))


class TranslatorTestThread(QThread):
    """翻译服务连接测试线程: 用所选翻译器实际翻译一条测试文本。

    直连测试不走缓存, 每次点击都是真实请求; 成功时返回测试译文。
    各翻译器的 _translate_chunk 内部吞异常只写日志, 因此空译文时
    挂临时 log handler 捕获 subtitle_translator 的 ERROR 记录, 把
    真实原因(网络超时/密钥无效/额度不足)带上反馈给用户。
    """

    # (测试译文) —— 译文非空即成功
    test_done = pyqtSignal(str)
    error = pyqtSignal(str)

    TEST_SOURCE_TEXT = "Hello, world. This is a connection test."
    TRANSLATOR_LOGGER_NAME = "subtitle_translator"

    def __init__(self, translator):
        super().__init__()
        self.translator = translator

    def run(self):
        import logging

        from videocaptioner.core.utils.cache import cache_bypass

        captured: list[str] = []

        class _CaptureHandler(logging.Handler):
            def emit(self, record):
                if record.levelno >= logging.ERROR:
                    captured.append(record.getMessage())

        capture = _CaptureHandler()
        translator_logger = logging.getLogger(self.TRANSLATOR_LOGGER_NAME)
        translator_logger.addHandler(capture)
        try:
            data = SubtitleProcessData(
                index=0,
                original_text=self.TEST_SOURCE_TEXT,
                translated_text="",
            )
            # 测试文本固定，LLM 通道若走 call_llm 的 1 小时缓存会直接命中
            # 上次结果——改坏 Key 后测试仍"正常"。线程级旁路保证真实请求。
            with cache_bypass():
                self.translator._translate_chunk([data])
            translated = (data.translated_text or "").strip()
            if translated:
                self.test_done.emit(translated)
                return

            detail = captured[-1] if captured else ""
            if detail:
                # 底层真实错误(截断), 便于区分网络超时/密钥无效/额度不足
                detail = detail if len(detail) <= 160 else detail[:160] + "..."
                self.error.emit(f"翻译返回为空。原因: {detail}")
            else:
                self.error.emit(
                    "翻译返回为空：请检查密钥是否有效、免费额度是否已用完"
                )
        except Exception as e:
            self.error.emit(str(e))
        finally:
            translator_logger.removeHandler(capture)
