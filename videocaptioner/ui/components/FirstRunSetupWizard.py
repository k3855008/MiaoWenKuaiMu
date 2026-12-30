# coding:utf-8
"""首次配置向导。

任务创建页的「首次配置向导」入口：四步完成 ①转录组件检测/安装
②翻译服务配置（百度免费 API / Ollama 本地大模型 / 暂不配置）
③字幕样式选择 ④完成汇总。每步配置即时写 cfg，"下一步"不强制
当前步完成；走完最后一步才置 setup_wizard_completed 标记并隐藏
任务页按钮，"跳过向导"不置位（按钮保留可再次进入）。
"""

import requests
from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    ComboBox,
    HyperlinkButton,
    InfoBar,
    InfoBarPosition,
    LineEdit,
    MessageBoxBase,
    PrimaryPushButton,
    PushButton,
    RadioButton,
    SubtitleLabel,
)

from videocaptioner.core.entities import (
    LLMServiceEnum,
    SubtitleLayoutEnum,
    SubtitleRenderModeEnum,
    TranslatorServiceEnum,
    TranscribeModelEnum,
    VideoQualityEnum,
)
from videocaptioner.core.llm.check_llm import check_llm_connection
from videocaptioner.core.translate.baidu_translator import BaiduTranslator
from videocaptioner.core.translate.base import SubtitleProcessData
from videocaptioner.core.utils.logger import setup_logger
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.components.FasterWhisperInstallWizard import (
    FasterWhisperInstallWizard,
    get_missing_install_items,
)

logger = setup_logger("setup_wizard")

OLLAMA_BASE = "http://localhost:11434"
OLLAMA_API_BASE = OLLAMA_BASE + "/v1"
OLLAMA_DEFAULT_MODEL = "qwen3:8b"
OLLAMA_DOWNLOAD_URL = "https://ollama.com/download"

# 字幕样式预设（与 resource/subtitle_style/*.json 对应，
# style_name 存储去前缀名字，_resolve_style_path 会自动补 ass-/rounded- 前缀）
ASS_PRESETS = [
    ("default", "默认样式（推荐）", "绿色描边经典字幕，适合大多数视频"),
    ("anime", "动漫风格", "字体圆润，适合二次元内容"),
    ("classic", "经典风格", "白字黑边，稳重清晰"),
    ("rose", "玫瑰风格", "粉色调，适合情感类内容"),
    ("variety", "综艺风格", "描边醒目，适合口播与综艺剪辑"),
    ("vertical", "竖排样式", "适合竖屏视频"),
    ("white", "纯白样式", "极简白字，适合背景干净的视频"),
]
ROUNDED_PRESETS = [
    ("default", "默认配色（推荐）", "深灰底白字圆角条"),
    ("blue", "深蓝配色", "深蓝底白字"),
    ("green", "荧光绿配色", "荧光绿底黑字"),
    ("dark", "深灰配色", "半透明深灰底白字"),
    ("white", "纯白配色", "白底黑字"),
]


def is_setup_completed() -> bool:
    """向导是否已完成（任务创建页据此显隐入口按钮）"""
    return bool(cfg.get(cfg.setup_wizard_completed))


class _BaiduTestThread(QThread):
    """百度翻译连接测试（真实翻译一句）"""

    test_done = pyqtSignal(bool, str)

    def __init__(self, app_id: str, secret_key: str, target_language):
        super().__init__()
        self._app_id = app_id
        self._secret_key = secret_key
        self._target = target_language

    def run(self):
        try:
            translator = BaiduTranslator(
                thread_num=1,
                batch_num=15,
                target_language=self._target,
                update_callback=None,
                app_id=self._app_id,
                secret_key=self._secret_key,
            )
            data = SubtitleProcessData(
                index=0, original_text="Hello, world. This is a test.", translated_text=""
            )
            translator._translate_chunk([data])
            translated = (data.translated_text or "").strip()
            if translated:
                self.test_done.emit(True, translated)
            else:
                self.test_done.emit(False, "译文为空，请检查 AppID 与密钥")
        except Exception as e:
            self.test_done.emit(False, str(e))


class _OllamaTestThread(QThread):
    """Ollama 连接测试（包装 check_llm_connection，避免冻结 UI）"""

    test_done = pyqtSignal(bool, str)

    def __init__(self, model: str):
        super().__init__()
        self._model = model

    def run(self):
        try:
            ok, msg = check_llm_connection(OLLAMA_API_BASE, "ollama", self._model)
            self.test_done.emit(ok, msg)
        except Exception as e:
            self.test_done.emit(False, str(e))


class _OllamaDetectThread(QThread):
    """Ollama 服务探测：/api/tags 可达性 + 已装模型列表"""

    detect_done = pyqtSignal(bool, list)

    def run(self):
        try:
            resp = requests.get(f"{OLLAMA_BASE}/api/tags", timeout=2)
            models = [
                m.get("name", "")
                for m in resp.json().get("models", [])
                if m.get("name")
            ]
            self.detect_done.emit(True, models)
        except Exception:
            self.detect_done.emit(False, [])


class FirstRunSetupWizard(MessageBoxBase):
    """首次配置向导：转录组件 → 翻译服务 → 字幕样式 → 完成"""

    setup_completed = pyqtSignal()

    # 进程级"本会话已跳过"：转录预检查据此不再重复弹四步向导
    # （重启软件后复位）。必须写类属性，实例属性会被遮蔽失效。
    session_dismissed: bool = False

    PAGE_TRANSLATE = 0
    PAGE_OLLAMA = 1
    PAGE_TRANSLATE_SKIP = 2

    def __init__(self, parent):
        super().__init__(parent)
        self.widget.setMinimumWidth(560)
        self._page = 0  # 0..3
        self.completed = False
        self._baidu_thread = None
        self._ollama_thread = None
        self._detect_thread = None

        self._setup_ui()
        self._prefill_translate_fields()
        self._refresh_transcribe_status()

        # 接管 yesButton（默认连接了 accept）
        try:
            self.yesButton.clicked.disconnect()
        except (TypeError, RuntimeError):
            pass
        self.yesButton.clicked.connect(self._on_next)
        self.yesButton.setText("下一步")
        self.cancelButton.setText("跳过向导")

    # ------------------------------------------------------------ UI 搭建
    def _setup_ui(self):
        self._stack = QStackedWidget(self)
        self._stack.addWidget(self._build_transcribe_page())  # 0
        self._stack.addWidget(self._build_translate_page())   # 1
        self._stack.addWidget(self._build_style_page())       # 2
        self._stack.addWidget(self._build_finish_page())      # 3
        self.viewLayout.addWidget(self._stack)

    def _build_transcribe_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)

        layout.addWidget(SubtitleLabel("第 1 步 · 转录组件", self))
        self.transcribe_status_label = BodyLabel("正在检测…", self)
        self.transcribe_status_label.setWordWrap(True)
        layout.addWidget(self.transcribe_status_label)

        row = QHBoxLayout()
        row.addStretch(1)
        self.install_btn = PrimaryPushButton("一键安装缺失组件", self)
        self.install_btn.clicked.connect(self._on_install_clicked)
        row.addWidget(self.install_btn)
        layout.addLayout(row)

        tip = BodyLabel(
            "加速程序与识别模型不随软件附带，首次使用需下载一次"
            "（视网络约 3~10 分钟），下载完成后自动继续。",
            self,
        )
        tip.setStyleSheet("color: #919191;")
        tip.setWordWrap(True)
        layout.addWidget(tip)
        return page

    def _build_translate_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)

        layout.addWidget(SubtitleLabel("第 2 步 · 翻译服务", self))
        intro = BodyLabel(
            "选择一种翻译方式（也可以先跳过，稍后在 设置 → 翻译 中配置）", self
        )
        intro.setStyleSheet("color: #919191;")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.baidu_radio = RadioButton("百度翻译（国内直连 · 免费不限量 · 推荐）", self)
        layout.addWidget(self.baidu_radio)
        self.ollama_radio = RadioButton("Ollama 本地大模型（免费 · 需已安装 Ollama）", self)
        layout.addWidget(self.ollama_radio)
        self.translate_skip_radio = RadioButton("暂不配置", self)
        layout.addWidget(self.translate_skip_radio)
        self.translate_skip_radio.setChecked(True)
        layout.addSpacing(6)

        # 子区域随单选切换
        self._translate_stack = QStackedWidget(self)

        # -- 百度区域 --
        baidu_page = QWidget(self)
        baidu_layout = QVBoxLayout(baidu_page)
        baidu_layout.setContentsMargins(20, 0, 0, 0)
        reg_row = QHBoxLayout()
        reg_hint = BodyLabel("注册后创建「通用翻译」应用，把 AppID 和密钥填到下面", self)
        reg_hint.setStyleSheet("color: #919191;")
        reg_row.addWidget(reg_hint, 1)
        reg_link = HyperlinkButton("", "前往注册", parent=self)
        from PyQt5.QtGui import QDesktopServices
        from PyQt5.QtCore import QUrl

        reg_link.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://fanyi-api.baidu.com/"))
        )
        reg_row.addWidget(reg_link)
        baidu_layout.addLayout(reg_row)

        self.baidu_appid_edit = LineEdit(self)
        self.baidu_appid_edit.setPlaceholderText("AppID")
        baidu_layout.addWidget(self.baidu_appid_edit)
        self.baidu_secret_edit = LineEdit(self)
        self.baidu_secret_edit.setPlaceholderText("密钥")
        self.baidu_secret_edit.setEchoMode(QLineEdit.Password)
        baidu_layout.addWidget(self.baidu_secret_edit)

        baidu_test_row = QHBoxLayout()
        self.baidu_test_btn = PushButton("测试连接", self)
        self.baidu_test_btn.clicked.connect(self._on_baidu_test)
        baidu_test_row.addWidget(self.baidu_test_btn)
        self.baidu_test_btn.setEnabled(False)
        self.baidu_appid_edit.textChanged.connect(
            lambda: self.baidu_test_btn.setEnabled(
                bool(self.baidu_appid_edit.text().strip()) and bool(self.baidu_secret_edit.text().strip())
            )
        )
        self.baidu_secret_edit.textChanged.connect(
            lambda: self.baidu_test_btn.setEnabled(
                bool(self.baidu_appid_edit.text().strip()) and bool(self.baidu_secret_edit.text().strip())
            )
        )
        self.baidu_result_label = BodyLabel("", self)
        baidu_test_row.addWidget(self.baidu_result_label, 1)
        baidu_layout.addLayout(baidu_test_row)
        self._translate_stack.addWidget(baidu_page)

        # -- Ollama 区域 --
        ollama_page = QWidget(self)
        ollama_layout = QVBoxLayout(ollama_page)
        ollama_layout.setContentsMargins(20, 0, 0, 0)
        self.ollama_status_label = BodyLabel("正在检测本机 Ollama…", self)
        self.ollama_status_label.setWordWrap(True)
        ollama_layout.addWidget(self.ollama_status_label)

        ollama_model_row = QHBoxLayout()
        ollama_model_row.addWidget(BodyLabel("模型", self))
        self.ollama_model_edit = LineEdit(self)
        self.ollama_model_edit.setText(OLLAMA_DEFAULT_MODEL)
        ollama_model_row.addWidget(self.ollama_model_edit, 1)
        self.ollama_redetect_btn = HyperlinkButton("", "重新检测", parent=self)
        self.ollama_redetect_btn.clicked.connect(self._start_ollama_detect)
        ollama_model_row.addWidget(self.ollama_redetect_btn)
        ollama_layout.addLayout(ollama_model_row)

        ollama_test_row = QHBoxLayout()
        self.ollama_test_btn = PushButton("测试连接", self)
        self.ollama_test_btn.clicked.connect(self._on_ollama_test)
        ollama_test_row.addWidget(self.ollama_test_btn)
        self.ollama_result_label = BodyLabel("", self)
        self.ollama_result_label.setWordWrap(True)
        ollama_test_row.addWidget(self.ollama_result_label, 1)
        ollama_layout.addLayout(ollama_test_row)

        self.ollama_download_link = HyperlinkButton("", "前往下载 Ollama", parent=self)
        from PyQt5.QtCore import QUrl
        from PyQt5.QtGui import QDesktopServices

        self.ollama_download_link.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(OLLAMA_DOWNLOAD_URL))
        )
        ollama_layout.addWidget(self.ollama_download_link)

        ollama_hint = BodyLabel(
            f"未安装模型时，安装好 Ollama 后在命令行运行: ollama pull {OLLAMA_DEFAULT_MODEL}",
            self,
        )
        ollama_hint.setStyleSheet("color: #919191;")
        ollama_hint.setWordWrap(True)
        ollama_layout.addWidget(ollama_hint)
        self._translate_stack.addWidget(ollama_page)

        # -- 暂不配置区域 --
        skip_page = QWidget(self)
        skip_layout = QVBoxLayout(skip_page)
        skip_layout.setContentsMargins(20, 0, 0, 0)
        skip_hint = BodyLabel(
            "翻译功能可稍后在 设置 → 翻译服务 中随时开启与配置。", self
        )
        skip_hint.setStyleSheet("color: #919191;")
        skip_hint.setWordWrap(True)
        skip_layout.addWidget(skip_hint)
        self._translate_stack.addWidget(skip_page)

        layout.addWidget(self._translate_stack)

        self.baidu_radio.toggled.connect(
            lambda: self._on_translate_radio_changed(self.PAGE_TRANSLATE)
        )
        self.ollama_radio.toggled.connect(
            lambda: self._on_translate_radio_changed(self.PAGE_OLLAMA)
        )
        self.translate_skip_radio.toggled.connect(
            lambda: self._on_translate_radio_changed(self.PAGE_TRANSLATE_SKIP)
        )
        # 时序修正：skip.setChecked(True) 发生在信号连接之前，初始化不会
        # 触发 handler —— 不补这一句，子区域会停留在百度页而选中态却是
        # "暂不配置"（默认显示百度输入框与注册地址）
        self._translate_stack.setCurrentIndex(self.PAGE_TRANSLATE_SKIP)
        return page

    def _build_style_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)

        layout.addWidget(SubtitleLabel("第 3 步 · 字幕样式", self))
        intro = BodyLabel(
            "选择合成视频时的字幕外观（可随时在 字幕样式 页面调整）", self
        )
        intro.setStyleSheet("color: #919191;")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.ass_default_radio = RadioButton("ASS 样式 · 默认（推荐）", self)
        layout.addWidget(self.ass_default_radio)
        ass_default_hint = BodyLabel(ASS_PRESETS[0][2], self)
        ass_default_hint.setStyleSheet("color: #919191;")
        ass_default_hint.setWordWrap(True)
        layout.addWidget(ass_default_hint)

        self.ass_preset_radio = RadioButton("ASS 样式 · 选择预设", self)
        layout.addWidget(self.ass_preset_radio)
        self.ass_preset_combo = ComboBox(self)
        for value, label, _desc in ASS_PRESETS[1:]:
            self.ass_preset_combo.addItem(label, userData=value)
        layout.addWidget(self.ass_preset_combo)

        self.rounded_radio = RadioButton("圆角背景 · 选择配色", self)
        layout.addWidget(self.rounded_radio)
        self.rounded_combo = ComboBox(self)
        for value, label, _desc in ROUNDED_PRESETS:
            self.rounded_combo.addItem(label, userData=value)
        layout.addWidget(self.rounded_combo)

        # 回显当前配置（构造期不写 cfg —— 跳过向导不应改动用户样式）
        self._style_interactive = False
        mode = cfg.subtitle_render_mode.value
        name = str(cfg.get(cfg.subtitle_style_name) or "")
        if mode == SubtitleRenderModeEnum.ROUNDED_BG:
            self.rounded_radio.setChecked(True)
            idx = self.rounded_combo.findData(name)
            if idx >= 0:
                self.rounded_combo.setCurrentIndex(idx)
        elif self.ass_preset_combo.findData(name) >= 0:
            self.ass_preset_radio.setChecked(True)
            self.ass_preset_combo.setCurrentIndex(self.ass_preset_combo.findData(name))
        else:
            self.ass_default_radio.setChecked(True)

        for radio in (
            self.ass_default_radio,
            self.ass_preset_radio,
            self.rounded_radio,
        ):
            radio.toggled.connect(self._apply_style_choice)
        self.ass_preset_combo.currentIndexChanged.connect(self._apply_style_choice)
        self.rounded_combo.currentIndexChanged.connect(self._apply_style_choice)
        self._style_interactive = True
        return page

    def _build_finish_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(SubtitleLabel("配置完成", self))
        self.finish_label = BodyLabel("", self)
        self.finish_label.setWordWrap(True)
        layout.addWidget(self.finish_label)
        tip = BodyLabel(
            "以上配置可随时在 设置 页面修改。", self
        )
        tip.setStyleSheet("color: #919191;")
        layout.addWidget(tip)
        return page

    # ------------------------------------------------------------ 页 1
    def _refresh_transcribe_status(self):
        missing = get_missing_install_items()
        self._transcribe_missing = missing
        lines = []
        if missing["program_missing"]:
            lines.append("✗ 加速程序未安装")
        elif missing["gpu_mismatch"]:
            lines.append("✗ 运行设备为 GPU 加速，但只安装了 CPU 版程序")
        if missing["model_missing"] and missing["model"]:
            lines.append(f"✗ 识别模型 {missing['model']['label']} 未下载")
        if lines:
            self.transcribe_status_label.setText("\n".join(lines))
            self.transcribe_status_label.setStyleSheet("color: #d13438;")
            self.install_btn.show()
        else:
            self.transcribe_status_label.setText("✓ 转录组件已就绪")
            self.transcribe_status_label.setStyleSheet("color: #13A10E;")
            self.install_btn.hide()

    def _on_install_clicked(self):
        missing = get_missing_install_items()
        if not (
            missing["program_missing"]
            or missing["gpu_mismatch"]
            or missing["model_missing"]
        ):
            self._refresh_transcribe_status()
            return
        wizard = FasterWhisperInstallWizard(self.window(), missing)
        if wizard.exec_install():
            InfoBar.success(
                title="转录组件已就绪",
                content="",
                duration=3000,
                position=InfoBarPosition.TOP,
                parent=self.window(),
            )
        self._refresh_transcribe_status()

    # ------------------------------------------------------------ 页 2
    def _persist_translate_choice(self):
        """离开翻译页时把当前选择即时落盘。

        修复：此前仅「测试连接」成功回调里才写 cfg，用户填完 AppID/密钥
        不点测试直接下一步时配置整体丢失（设置页翻译服务未选中、参数为空）。
        """
        if self.baidu_radio.isChecked():
            app_id = self.baidu_appid_edit.text().strip()
            secret = self.baidu_secret_edit.text().strip()
            if app_id and secret:
                cfg.translator_service.value = TranslatorServiceEnum.BAIDU
                cfg.baidu_app_id.value = app_id
                cfg.baidu_secret_key.value = secret
                cfg.save()
        elif self.ollama_radio.isChecked():
            model = self.ollama_model_edit.text().strip() or OLLAMA_DEFAULT_MODEL
            cfg.llm_service.value = LLMServiceEnum.OLLAMA
            cfg.ollama_model.value = model
            cfg.ollama_api_base.value = OLLAMA_API_BASE
            cfg.save()

    def _prefill_translate_fields(self):
        """回显已有配置（与样式页回显逻辑一致，跳过向导不改动任何值）"""
        if str(cfg.get(cfg.baidu_app_id) or "").strip():
            self.baidu_appid_edit.setText(str(cfg.get(cfg.baidu_app_id)))
        if str(cfg.get(cfg.baidu_secret_key) or "").strip():
            self.baidu_secret_edit.setText(str(cfg.get(cfg.baidu_secret_key)))
        if cfg.llm_service.value == LLMServiceEnum.OLLAMA and str(
            cfg.ollama_model.value or ""
        ).strip():
            self.ollama_model_edit.setText(str(cfg.ollama_model.value))

    def _on_translate_radio_changed(self, page_index: int):
        if not (
            self.baidu_radio.isChecked()
            or self.ollama_radio.isChecked()
            or self.translate_skip_radio.isChecked()
        ):
            return  # 初始化期间信号全灭，避免抖动
        self._translate_stack.setCurrentIndex(page_index)
        if page_index == self.PAGE_OLLAMA:
            self._start_ollama_detect()

    def _start_ollama_detect(self):
        self.ollama_status_label.setText("正在检测本机 Ollama…")
        self.ollama_status_label.setStyleSheet("color: #919191;")
        self.ollama_download_link.hide()
        self.ollama_test_btn.setEnabled(False)
        self._detect_thread = _OllamaDetectThread()
        self._detect_thread.detect_done.connect(self._on_ollama_detected)
        self._detect_thread.start()

    def _on_ollama_detected(self, ok: bool, models: list):
        if ok:
            if models:
                shown = "、".join(models[:3]) + ("…" if len(models) > 3 else "")
                self.ollama_status_label.setText(
                    f"✓ Ollama 运行中（本机已装: {shown}）"
                )
                # 检测到的模型自动回填（推荐模型优先）
                if OLLAMA_DEFAULT_MODEL in models:
                    self.ollama_model_edit.setText(OLLAMA_DEFAULT_MODEL)
                elif not self.ollama_model_edit.text().strip():
                    self.ollama_model_edit.setText(models[0])
            else:
                self.ollama_status_label.setText("✓ Ollama 运行中（尚未安装模型）")
            self.ollama_status_label.setStyleSheet("color: #13A10E;")
            self.ollama_test_btn.setEnabled(True)
            self.ollama_download_link.hide()
        else:
            self.ollama_status_label.setText(
                "✗ 未检测到 Ollama。下载安装并启动后，点击「重新检测」。"
            )
            self.ollama_status_label.setStyleSheet("color: #d13438;")
            self.ollama_test_btn.setEnabled(False)
            self.ollama_download_link.show()

    def _on_ollama_test(self):
        model = self.ollama_model_edit.text().strip() or OLLAMA_DEFAULT_MODEL
        self.ollama_model_edit.setText(model)
        self.ollama_test_btn.setEnabled(False)
        self.ollama_test_btn.setText("测试中…")
        self.ollama_result_label.setText("")
        self._ollama_thread = _OllamaTestThread(model)
        self._ollama_thread.test_done.connect(
            lambda ok, msg: self._on_ollama_test_done(ok, msg, model)
        )
        self._ollama_thread.start()

    def _on_ollama_test_done(self, ok: bool, msg: str, model: str):
        self.ollama_test_btn.setEnabled(True)
        self.ollama_test_btn.setText("测试连接")
        if ok:
            cfg.llm_service.value = LLMServiceEnum.OLLAMA
            cfg.ollama_model.value = model
            cfg.ollama_api_base.value = OLLAMA_API_BASE
            cfg.save()
            self.ollama_result_label.setText(f"✓ 连接成功（译文: {msg}）")
            self.ollama_result_label.setStyleSheet("color: #13A10E;")
        else:
            self.ollama_result_label.setText(f"✗ {msg}")
            self.ollama_result_label.setStyleSheet("color: #d13438;")

    def _on_baidu_test(self):
        app_id = self.baidu_appid_edit.text().strip()
        secret = self.baidu_secret_edit.text().strip()
        if not app_id or not secret:
            InfoBar.warning("无法测试", "请先填写 AppID 和密钥", parent=self)
            return
        self.baidu_test_btn.setEnabled(False)
        self.baidu_test_btn.setText("测试中…")
        self.baidu_result_label.setText("")
        self._baidu_thread = _BaiduTestThread(
            app_id, secret, cfg.target_language.value
        )
        self._baidu_thread.test_done.connect(self._on_baidu_test_done)
        self._baidu_thread.start()

    def _on_baidu_test_done(self, ok: bool, msg: str):
        self.baidu_test_btn.setEnabled(True)
        self.baidu_test_btn.setText("测试连接")
        if ok:
            cfg.translator_service.value = TranslatorServiceEnum.BAIDU
            cfg.baidu_app_id.value = self.baidu_appid_edit.text().strip()
            cfg.baidu_secret_key.value = self.baidu_secret_edit.text().strip()
            cfg.save()
            self.baidu_result_label.setText(f"✓ 连接成功（译文: {msg}）")
            self.baidu_result_label.setStyleSheet("color: #13A10E;")
        else:
            self.baidu_result_label.setText(f"✗ {msg}")
            self.baidu_result_label.setStyleSheet("color: #d13438;")

    # ------------------------------------------------------------ 页 3
    def _apply_style_choice(self):
        """选择即时写 cfg（下一步不强制，配置以选择为准）"""
        if not self._style_interactive:
            return  # 构造/回显期间不落盘
        if not (
            self.ass_default_radio.isChecked()
            or self.ass_preset_radio.isChecked()
            or self.rounded_radio.isChecked()
        ):
            return  # 初始化期间信号全灭
        if self.rounded_radio.isChecked():
            cfg.subtitle_render_mode.value = SubtitleRenderModeEnum.ROUNDED_BG
            name = self.rounded_combo.currentData() or "default"
            cfg.subtitle_style_name.value = name
        else:
            cfg.subtitle_render_mode.value = SubtitleRenderModeEnum.ASS_STYLE
            if self.ass_preset_radio.isChecked():
                name = self.ass_preset_combo.currentData() or "default"
            else:
                name = "default"
            cfg.subtitle_style_name.value = name
        cfg.save()

    # ------------------------------------------------------------ 翻页
    def _refresh_finish_page(self):
        lines = ["本次配置结果："]
        # 转录组件
        missing = get_missing_install_items()
        if missing["program_missing"] or missing["gpu_mismatch"] or missing["model_missing"]:
            lines.append("• 转录组件：尚未安装（点开始转录时会再次引导安装）")
        else:
            lines.append("• 转录组件：已就绪")
        # 翻译服务
        service = cfg.translator_service.value
        if service == TranslatorServiceEnum.BAIDU and str(
            cfg.get(cfg.baidu_app_id) or ""
        ).strip():
            lines.append("• 翻译服务：百度翻译（已配置）")
        elif cfg.llm_service.value == LLMServiceEnum.OLLAMA:
            lines.append(f"• 翻译服务：Ollama 本地大模型（{cfg.ollama_model.value}）")
        else:
            lines.append("• 翻译服务：暂未配置（可稍后在 设置 中填写）")
        # 字幕样式
        mode = cfg.subtitle_render_mode.value
        lines.append(f"• 字幕样式：{mode.value}（{cfg.subtitle_style_name.value}）")
        # 一键流程默认值
        lines.append(
            "• 一键流程：FasterWhisper 本地转录 · 字幕翻译（译文在上）· 极高质量合成"
        )
        self.finish_label.setText("\n".join(lines))

    def _on_next(self):
        if self._page < 3:
            if self._page == 1:
                # 离开翻译页前把当前选择落盘（未点测试连接也不丢配置）
                self._persist_translate_choice()
            self._page += 1
            self._stack.setCurrentIndex(self._page)
            if self._page == 1:
                self._start_ollama_detect()
            elif self._page == 3:
                self._refresh_finish_page()
                self.yesButton.setText("完成")
        else:
            self._finish()

    def _finish(self):
        # 一键流程默认值：完成向导即可导入视频一键跑通全流程
        # （转录接口=本地 FasterWhisper[向导已装程序+模型]、字幕翻译开、
        #  译文在上、合成极高质量）
        cfg.transcribe_model.value = TranscribeModelEnum.FASTER_WHISPER
        cfg.need_translate.value = True
        cfg.subtitle_layout.value = SubtitleLayoutEnum.TRANSLATE_ON_TOP
        cfg.video_quality.value = VideoQualityEnum.ULTRA_HIGH
        cfg.setup_wizard_completed.value = True
        cfg.save()
        self.completed = True
        self.setup_completed.emit()
        self.accept()

    def reject(self):
        """跳过向导：置进程级会话标记（转录预检查不再重复弹四步向导）。

        必须写类属性 —— self.session_dismissed = True 会生成实例属性
        遮蔽类属性，下次新建向导实例时标记就丢了。
        """
        FirstRunSetupWizard.session_dismissed = True
        super().reject()

    def exec_setup(self) -> bool:
        """模态运行，返回是否走完了配置（跳过返回 False）"""
        self.exec_()
        return self.completed
