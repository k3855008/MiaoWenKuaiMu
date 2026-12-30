import os
import shutil
import subprocess
from pathlib import Path

from PyQt5.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QShowEvent
from PyQt5.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    ComboBox,
    ComboBoxSettingCard,
    HyperlinkButton,
    HyperlinkCard,
    InfoBar,
    InfoBarPosition,
    MessageBoxBase,
    ProgressBar,
    PushButton,
    SettingCardGroup,
    SingleDirectionScrollArea,
    SubtitleLabel,
    SwitchSettingCard,
    TableItemDelegate,
    TableWidget,
)
from qfluentwidgets import FluentIcon as FIF

from videocaptioner.config import BIN_PATH, MODEL_PATH, RESOURCE_PATH
from videocaptioner.core.entities import (
    FasterWhisperModelEnum,
    TranscribeLanguageEnum,
    VadMethodEnum,
)
from videocaptioner.core.utils.platform_utils import open_folder
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.components.LineEditSettingCard import LineEditSettingCard
from videocaptioner.ui.components.SpinBoxSettingCard import DoubleSpinBoxSettingCard
from videocaptioner.ui.thread.file_download_thread import FileDownloadThread
from videocaptioner.ui.thread.modelscope_download_thread import ModelscopeDownloadThread


def _get_model_dir() -> Path:
    """当前生效的模型目录（用户可在模型管理对话框中选择，默认 MODEL_PATH）"""
    try:
        val = cfg.faster_whisper_model_dir.value
    except Exception:
        return Path(MODEL_PATH)
    if val and str(val).strip():
        return Path(str(val).strip())
    return Path(MODEL_PATH)


def _get_bin_dir() -> Path:
    """当前生效的 Faster Whisper 程序目录（用户可选择，默认 BIN_PATH）"""
    try:
        val = cfg.faster_whisper_bin_dir.value
    except Exception:
        return Path(BIN_PATH)
    if val and str(val).strip():
        return Path(str(val).strip())
    return Path(BIN_PATH)

# 在文件开头添加常量定义
FASTER_WHISPER_PROGRAMS = [
    {
        "label": "GPU（cuda） + CPU 版本",
        "value": "faster-whisper-gpu.7z",
        "type": "GPU",
        "size": "1.35 GB",
        "downloadLink": "https://modelscope.cn/models/bkfengg/whisper-cpp/resolve/master/Faster-Whisper-XXL_r245.2_windows.7z",
    },
    {
        "label": "CPU版本",
        "value": "faster-whisper.exe",
        "type": "CPU",
        "size": "78.7 MB",
        "downloadLink": "https://modelscope.cn/models/bkfengg/whisper-cpp/resolve/master/whisper-faster.exe",
    },
]

FASTER_WHISPER_MODELS = [
    {
        "label": "Tiny",
        "value": "faster-whisper-tiny",
        "size": "77824",
        "downloadLink": "https://huggingface.co/Systran/faster-whisper-tiny",
        "modelScopeLink": "pengzhendong/faster-whisper-tiny",
    },
    {
        "label": "Base",
        "value": "faster-whisper-base",
        "size": "148480",
        "downloadLink": "https://huggingface.co/Systran/faster-whisper-base",
        "modelScopeLink": "pengzhendong/faster-whisper-base",
    },
    {
        "label": "Small",
        "value": "faster-whisper-small",
        "size": "495616",
        "downloadLink": "https://huggingface.co/Systran/faster-whisper-small",
        "modelScopeLink": "pengzhendong/faster-whisper-small",
    },
    {
        "label": "Medium",
        "value": "faster-whisper-medium",
        "size": "1572864",
        "downloadLink": "https://huggingface.co/Systran/faster-whisper-medium",
        "modelScopeLink": "pengzhendong/faster-whisper-medium",
    },
    {
        "label": "Large-v1",
        "value": "faster-whisper-large-v1",
        "size": "3145728",
        "downloadLink": "https://huggingface.co/Systran/faster-whisper-large-v1",
        "modelScopeLink": "pengzhendong/faster-whisper-large-v1",
    },
    {
        "label": "Large-v2",
        "value": "faster-whisper-large-v2",
        "size": "3145728",
        "downloadLink": "https://huggingface.co/Systran/faster-whisper-large-v2",
        "modelScopeLink": "pengzhendong/faster-whisper-large-v2",
    },
    {
        "label": "Large-v3",
        "value": "faster-whisper-large-v3",
        "size": "3145728",
        "downloadLink": "https://huggingface.co/Systran/faster-whisper-large-v3",
        "modelScopeLink": "pengzhendong/faster-whisper-large-v3",
    },
    {
        "label": "Large-v3-turbo",
        "value": "faster-whisper-large-v3-turbo",
        "size": "1720320",
        "downloadLink": "https://huggingface.co/Systran/faster-whisper-large-v3-turbo",
        "modelScopeLink": "pengzhendong/faster-whisper-large-v3-turbo",
    },
]


# 在类外添加这个工具函数
def _find_xxl_exe(bin_path):
    """在程序目录下查找 faster-whisper-xxl.exe。

    覆盖多种布局: 标准下载解压(Faster-Whisper-XXL 子目录)、直接选到
    XXL 目录本身、7z 嵌套解压(多层同名目录)。前 3 层深度内搜索。
    """
    xxl_name = "faster-whisper-xxl.exe" if os.name == "nt" else "faster-whisper-xxl"
    candidates = [
        bin_path / "Faster-Whisper-XXL" / xxl_name,
        bin_path / xxl_name,
        bin_path / "Faster-Whisper-XXL" / "Faster-Whisper-XXL" / xxl_name,
    ]
    for p in candidates:
        if p.is_file():
            return p
    base_depth = len(bin_path.parts)
    try:
        for p in bin_path.rglob(xxl_name):
            if len(p.parts) - base_depth <= 3:
                return p
    except OSError:
        pass
    return None


def check_faster_whisper_exists() -> tuple[bool, list[str]]:
    """检查 faster-whisper 程序是否存在

    检查当前程序位置(_get_bin_dir)下的多种目录布局:
    1. faster-whisper.exe (CPU 单文件版)
    2. faster-whisper-xxl.exe (GPU+CPU 版, 多种解压布局)

    Returns:
        tuple[bool, list[str]]: (是否存在程序, 已安装的版本列表)
    """
    bin_path = _get_bin_dir()
    installed_versions = []

    # xxl 版同时支持 GPU 与 CPU
    if _find_xxl_exe(bin_path):
        installed_versions.extend(["GPU", "CPU"])

    # 检查 faster-whisper.exe(CPU 单文件版)
    if (bin_path / "faster-whisper.exe").is_file():
        installed_versions.append("CPU")
    installed_versions = list(set(installed_versions))

    return bool(installed_versions), installed_versions


# 添加新的解压线程类
def _find_7z() -> str | None:
    """查找可用的 7z 解压程序。

    优先级：软件自带 7zr.exe → 系统安装的 7-Zip（PATH/常见位置）。
    GPU 版 7z 包使用 BCJ2 压缩滤镜，py7zr 明确不支持（纯 Python 实现
    无法做 x86 指令预变换），未装 7-Zip 的机器回退 py7zr 必然失败——
    因此随包捆绑官方单文件 7zr.exe（仅支持 .7z 格式，参数与 7z 兼容，
    约 600KB），保证任何机器开箱即可解压。
    """
    for p in (
        RESOURCE_PATH / "bin" / "7zr.exe",
        BIN_PATH / "7zr.exe",
    ):
        if p.is_file():
            return str(p)
    w = shutil.which("7z") or shutil.which("7za") or shutil.which("7zr")
    if w:
        return w
    for p in (
        Path(r"C:\Program Files\7-Zip\7z.exe"),
        Path(r"C:\Program Files (x86)\7-Zip\7z.exe"),
    ):
        if p.is_file():
            return str(p)
    return None


class UnzipThread(QThread):
    """7z解压线程"""

    finished = pyqtSignal()  # 解压完成信号
    error = pyqtSignal(str)  # 解压错误信号

    def __init__(self, zip_file, extract_path):
        super().__init__()
        self.zip_file = zip_file
        self.extract_path = extract_path

    def run(self):
        try:
            seven_zip = _find_7z()
            if seven_zip:
                subprocess.run(
                    [seven_zip, "x", self.zip_file, f"-o{self.extract_path}", "-y"],
                    check=True,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
            else:
                # 系统未装 7-Zip 时回退到纯 Python 解压, 避免 1.35GB 下载后无法安装
                import py7zr

                with py7zr.SevenZipFile(self.zip_file, mode="r") as z:
                    z.extractall(path=self.extract_path)
            # 删除压缩包
            os.remove(self.zip_file)
            self.finished.emit()
        except subprocess.CalledProcessError as e:
            self.error.emit(f"解压失败: {str(e)}")
        except Exception as e:
            self.error.emit(str(e))


class FasterWhisperDownloadDialog(MessageBoxBase):
    """Faster Whisper 下载对话框"""

    # 添加类变量跟踪下载状态
    is_downloading = False

    def __init__(self, parent=None, setting_widget=None):
        super().__init__(parent)
        self.widget.setMinimumWidth(600)
        self.program_download_thread = None
        self.model_download_thread = None
        self._setup_ui()
        self._connect_signals()
        self.setting_widget = setting_widget

    def _setup_ui(self):
        """设置UI"""
        layout = QVBoxLayout()
        self._setup_program_section(layout)
        layout.addSpacing(20)
        self._setup_model_section(layout)
        self._setup_progress_section(layout)

        self.viewLayout.addLayout(layout)
        self.cancelButton.setText(self.tr("关闭"))
        self.yesButton.hide()

    def _setup_program_section(self, layout):
        """设置程序下载部分UI"""
        # 标题和按钮的水平布局
        title_layout = QHBoxLayout()

        # 标题
        faster_whisper_title = SubtitleLabel(self.tr("Faster Whisper 下载"), self)
        title_layout.addWidget(faster_whisper_title)

        # 添加打开文件夹按钮
        open_folder_btn = HyperlinkButton("", self.tr("打开程序文件夹"), parent=self)
        open_folder_btn.setIcon(FIF.FOLDER)
        open_folder_btn.clicked.connect(self._open_program_folder)
        title_layout.addStretch()
        title_layout.addWidget(open_folder_btn)

        layout.addLayout(title_layout)
        layout.addSpacing(8)

        # 程序位置选择行
        bindir_layout = QHBoxLayout()
        bindir_layout.addWidget(BodyLabel(self.tr("程序位置"), self))
        self.bin_dir_value_label = BodyLabel(str(_get_bin_dir()), self)
        self.bin_dir_value_label.setStyleSheet("color: #919191;")
        self.change_bin_dir_btn = PushButton(self.tr("更改位置"), self)
        self.change_bin_dir_btn.clicked.connect(self._choose_bin_dir)
        self.reset_bin_dir_btn = HyperlinkButton("", self.tr("恢复默认"), parent=self)
        self.reset_bin_dir_btn.clicked.connect(self._reset_bin_dir)
        bindir_layout.addWidget(self.bin_dir_value_label, 1)
        bindir_layout.addWidget(self.change_bin_dir_btn)
        bindir_layout.addWidget(self.reset_bin_dir_btn)
        layout.addLayout(bindir_layout)

        # 程序目录加载状态提示(绿色正常/红色异常)
        self.bin_status_label = BodyLabel("", self)
        layout.addWidget(self.bin_status_label)
        self._update_bin_status()
        layout.addSpacing(8)

        # 程序状态与下载控件（可随程序位置变化重建）
        self._program_status_container = QWidget(self)
        self._program_status_layout = QVBoxLayout(self._program_status_container)
        self._program_status_layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._program_status_container)
        self._rebuild_program_status_section()

    def _rebuild_program_status_section(self):
        """根据当前程序位置重建已安装状态与下载控件"""
        # 清空旧控件
        while self._program_status_layout.count():
            item = self._program_status_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
            elif item.layout():
                while item.layout().count():
                    sub = item.layout().takeAt(0)
                    if sub.widget():
                        sub.widget().deleteLater()

        has_program, installed_versions = check_faster_whisper_exists()

        if has_program:
            # 显示已安装版本
            versions_text = " + ".join(installed_versions)
            program_status = BodyLabel(self.tr(f"已安装版本: {versions_text}"), self)
            program_status.setStyleSheet("color: green")
            self._program_status_layout.addWidget(program_status)

            # 添加说明标签
            if len(installed_versions) == 1:
                desc_label = BodyLabel(self.tr("您可以继续下载其他版本:"), self)
                self._program_status_layout.addWidget(desc_label)
        else:
            desc_label = BodyLabel(self.tr("未下载Faster Whisper 程序"), self)
            self._program_status_layout.addWidget(desc_label)

        # 下载控件
        program_layout = QHBoxLayout()
        self.program_combo = ComboBox(self)
        self.program_combo.setFixedWidth(300)
        self.program_combo.hide()

        # 只显示未安装的版本
        for program in FASTER_WHISPER_PROGRAMS:
            version_type = program["type"]
            if version_type not in installed_versions:
                self.program_combo.addItem(f"{program['label']} ({program['size']})")

        # 如果还有可下载的版本，显示下载控件
        if self.program_combo.count() > 0:
            self.program_combo.show()
            self.program_download_btn = PushButton(self.tr("下载程序"), self)
            self.program_download_btn.clicked.connect(self._start_download)
            program_layout.addWidget(self.program_combo)
            program_layout.addWidget(self.program_download_btn)
            program_layout.addStretch()
            self._program_status_layout.addLayout(program_layout)

        self._update_bin_status()

    def _update_bin_status(self):
        """更新程序目录加载状态提示(绿色正常/红色异常)"""
        has_program, versions = check_faster_whisper_exists()
        if has_program:
            self.bin_status_label.setText(
                self.tr(f"✓ 程序加载正常（{' + '.join(versions)} 版本已就绪）")
            )
            self.bin_status_label.setStyleSheet("color: #2ecc71;")
        else:
            self.bin_status_label.setText(
                self.tr("✗ 未找到 Faster Whisper 程序，请下载程序或更改程序位置")
            )
            self.bin_status_label.setStyleSheet("color: #ff6b6b;")
        self._sync_widget_height()

    def _update_model_status(self):
        """更新模型目录加载状态提示(绿色正常/红色异常)"""
        model_dir = _get_model_dir()
        available = [
            m["label"]
            for m in FASTER_WHISPER_MODELS
            if (model_dir / m["value"] / "model.bin").is_file()
        ]
        if available:
            self.model_status_label.setText(
                self.tr(f"✓ 模型加载正常：{'、'.join(available)}（共 {len(available)} 个）")
            )
            self.model_status_label.setStyleSheet("color: #2ecc71;")
        else:
            self.model_status_label.setText(
                self.tr("✗ 未检测到已下载模型，请下载模型或更改模型位置")
            )
            self.model_status_label.setStyleSheet("color: #ff6b6b;")
        self._sync_widget_height()

    def _choose_bin_dir(self):
        """选择 Faster Whisper 程序存放位置（可复用旧版本已下载的程序）"""
        from PyQt5.QtWidgets import QFileDialog

        current = str(_get_bin_dir())
        folder = QFileDialog.getExistingDirectory(
            self, self.tr("选择程序文件夹"), current
        )
        if not folder:
            return
        cfg.faster_whisper_bin_dir.value = folder
        cfg.save()
        self.bin_dir_value_label.setText(folder)
        self._rebuild_program_status_section()
        InfoBar.success(
            self.tr("程序位置已更新"),
            self.tr("已重新识别该目录下的程序"),
            duration=3000,
            parent=self,
        )

    def _reset_bin_dir(self):
        """恢复默认程序位置"""
        cfg.faster_whisper_bin_dir.value = ""
        cfg.save()
        self.bin_dir_value_label.setText(str(BIN_PATH))
        self._rebuild_program_status_section()

    def _setup_model_section(self, layout):
        """设置模型下载部分UI"""
        # 标题和按钮的水平布局
        title_layout = QHBoxLayout()

        # 标题
        model_title = SubtitleLabel(self.tr("模型下载"), self)
        title_layout.addWidget(model_title)

        # 添加打开文件夹按钮
        open_folder_btn = HyperlinkButton("", self.tr("打开模型文件夹"), parent=self)
        open_folder_btn.setIcon(FIF.FOLDER)
        open_folder_btn.clicked.connect(self._open_model_folder)
        title_layout.addStretch()
        title_layout.addWidget(open_folder_btn)

        layout.addLayout(title_layout)
        layout.addSpacing(8)

        # 模型位置选择行
        dir_layout = QHBoxLayout()
        self.model_dir_label = BodyLabel(self.tr("模型位置"), self)
        self.model_dir_value_label = BodyLabel(str(_get_model_dir()), self)
        self.model_dir_value_label.setStyleSheet("color: #919191;")
        self.change_dir_btn = PushButton(self.tr("更改位置"), self)
        self.change_dir_btn.clicked.connect(self._choose_model_dir)
        self.reset_dir_btn = HyperlinkButton("", self.tr("恢复默认"), parent=self)
        self.reset_dir_btn.clicked.connect(self._reset_model_dir)
        dir_layout.addWidget(self.model_dir_label)
        dir_layout.addWidget(self.model_dir_value_label, 1)
        dir_layout.addWidget(self.change_dir_btn)
        dir_layout.addWidget(self.reset_dir_btn)
        layout.addLayout(dir_layout)

        # 模型目录加载状态提示(绿色正常/红色异常)
        self.model_status_label = BodyLabel("", self)
        layout.addWidget(self.model_status_label)
        self._update_model_status()
        layout.addSpacing(8)

        # 模型表格
        self.model_table = self._create_model_table()
        self._populate_model_table()
        layout.addWidget(self.model_table)

    def _populate_model_table(self):
        """填充模型表格数据"""
        self.model_table.setRowCount(len(FASTER_WHISPER_MODELS))
        for i, model in enumerate(FASTER_WHISPER_MODELS):
            self._add_model_row(i, model)
        self._update_model_status()

    def _create_model_table(self):
        """创建模型表格"""
        table = TableWidget(self)
        table.setEditTriggers(TableWidget.NoEditTriggers)
        table.setSelectionMode(TableWidget.NoSelection)
        table.setColumnCount(4)
        table.setHorizontalHeaderLabels(
            [self.tr("模型名称"), self.tr("大小"), self.tr("状态"), self.tr("操作")]
        )

        # 设置表格样式
        table.setBorderVisible(True)
        table.setBorderRadius(8)
        table.setItemDelegate(TableItemDelegate(table))

        # 设置列宽
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        header.setSectionResizeMode(2, QHeaderView.Fixed)
        header.setSectionResizeMode(3, QHeaderView.Fixed)

        table.setColumnWidth(1, 100)
        table.setColumnWidth(2, 80)
        table.setColumnWidth(3, 150)

        # 设置行高
        row_height = 45
        table.verticalHeader().setDefaultSectionSize(row_height)

        # 设置表格高度
        header_height = 20
        max_visible_rows = 6
        table_height = row_height * max_visible_rows + header_height + 15
        table.setFixedHeight(table_height)

        return table

    def _setup_progress_section(self, layout):
        """设置进度显示部分UI"""
        # 进度区常驻占位：容器固定高度，布局永不变化。
        # - 若动态 show()/hide() 进度条本体，MessageBoxBase 打开时已按旧内容定
        #   尺寸，新出现的控件会叠印在模型表格上（下载文字与表格行重叠无法阅读）；
        # - 若进度条一直可见，空闲时又会显示一条白色轨道。
        # 折中：容器永远占 4px 位，进度条只在下载时可见，布局尺寸始终不变。
        self.progress_bar = ProgressBar(self)
        self.progress_bar.setVisible(False)
        self._bar_container = QWidget(self)
        bar_layout = QVBoxLayout(self._bar_container)
        bar_layout.setContentsMargins(0, 0, 0, 0)
        bar_layout.addWidget(self.progress_bar)
        self._bar_container.setFixedHeight(self.progress_bar.height())
        self.progress_label = BodyLabel("", self)
        layout.addWidget(self._bar_container)
        layout.addWidget(self.progress_label)

    def _sync_widget_height(self):
        """让弹窗高度始终匹配内容高度。

        红字/绿字提示、程序区行数会随状态增减 1~2 行，而弹窗高度不会自动
        跟随 —— 内容变多时底部进度行被挤出弹窗、叠印在表格行上。
        每次内容变化后调用本方法，高度随 sizeHint 重设，根治溢出。
        """
        self.widget.setFixedHeight(max(self.widget.sizeHint().height(), 360))

    def showEvent(self, e):
        super().showEvent(e)
        # 布局激活后再校准一次高度（此刻各标签文字已就位）
        QTimer.singleShot(0, self._sync_widget_height)

    def _populate_model_table(self):
        """填充模型表格数据"""
        self.model_table.setRowCount(len(FASTER_WHISPER_MODELS))
        for i, model in enumerate(FASTER_WHISPER_MODELS):
            self._add_model_row(i, model)

    def _add_model_row(self, row, model):
        """添加模型表格行"""
        # 模型名称
        name_item = QTableWidgetItem(model["label"])
        name_item.setTextAlignment(Qt.AlignCenter)  # type: ignore
        self.model_table.setItem(row, 0, name_item)

        # 大小
        size_item = QTableWidgetItem(f"{int(model['size']) / 1024:.1f} MB")
        size_item.setTextAlignment(Qt.AlignCenter)  # type: ignore
        self.model_table.setItem(row, 1, size_item)

        # 状态 - 检查model.bin文件是否存在
        model_path = os.path.join(str(_get_model_dir()), model["value"])
        model_bin_path = os.path.join(model_path, "model.bin")
        is_downloaded = os.path.exists(model_bin_path)

        status_item = QTableWidgetItem(
            self.tr("已下载") if is_downloaded else self.tr("未下载")
        )
        if is_downloaded:
            status_item.setForeground(Qt.green)  # type: ignore
        status_item.setTextAlignment(Qt.AlignCenter)  # type: ignore
        self.model_table.setItem(row, 2, status_item)

        # 下载按钮
        button_container = QWidget()
        button_layout = QHBoxLayout(button_container)
        button_layout.setContentsMargins(4, 4, 4, 4)

        download_btn = HyperlinkButton(
            "",
            self.tr("重新下载") if is_downloaded else self.tr("下载"),
            parent=self,
        )
        download_btn.setIcon(FIF.DOWNLOAD)
        download_btn.clicked.connect(lambda checked, r=row: self._download_model(r))

        button_layout.addStretch()
        button_layout.addWidget(download_btn)
        button_layout.addStretch()
        self.model_table.setCellWidget(row, 3, button_container)

    def _connect_signals(self):
        """连接信号"""
        self.rejected.connect(self._on_dialog_reject)

    def _start_download(self):
        """开始下载"""
        if FasterWhisperDownloadDialog.is_downloading:
            InfoBar.warning(
                self.tr("下载进行中"),
                self.tr("请等待当前下载任务完成"),
                duration=3000,
                parent=self,
            )
            return

        FasterWhisperDownloadDialog.is_downloading = True
        # 禁用所有下载按钮
        self._set_all_download_buttons_enabled(False)

        # 获取选中的文本
        selected_text = self.program_combo.currentText()

        # 从显示文本中提取程序标签
        selected_label = selected_text.split(" (")[0]

        # 根据标签找到对应的程序配置
        program = next(
            (p for p in FASTER_WHISPER_PROGRAMS if p["label"] == selected_label), None
        )

        if not program:
            InfoBar.error(
                self.tr("下载错误"),
                self.tr("未找到对应的程序配置"),
                duration=3000,
                parent=self,
            )
            FasterWhisperDownloadDialog.is_downloading = False
            self._set_all_download_buttons_enabled(True)
            return

        # 确保程序目录存在
        bin_dir = str(_get_bin_dir())
        try:
            os.makedirs(bin_dir, exist_ok=True)
        except Exception as e:
            # 目录创建失败(无效盘符/无权限)必须回滚状态, 否则
            # is_downloading 永久卡 True, 所有下载按钮禁用到重启
            InfoBar.error(
                self.tr("程序目录创建失败"),
                self.tr(str(e)),
                duration=3000,
                parent=self,
            )
            FasterWhisperDownloadDialog.is_downloading = False
            self._set_all_download_buttons_enabled(True)
            self.program_download_btn.setEnabled(True)
            self.program_combo.setEnabled(True)
            return

        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.progress_label.setText("")
        self.program_download_btn.setEnabled(False)
        self.program_combo.setEnabled(False)

        # 直接下载到程序目录
        save_path = os.path.join(bin_dir, program["value"])

        self.program_download_thread = FileDownloadThread(
            program["downloadLink"], save_path
        )
        self.program_download_thread.progress.connect(
            self._on_program_download_progress
        )
        self.program_download_thread.download_finished.connect(
            lambda: self._on_program_download_finished(save_path)
        )
        self.program_download_thread.error.connect(self._on_program_download_error)
        self.program_download_thread.start()

    def _on_program_download_progress(self, value, status_msg):
        """更新程序下载进度"""
        self.progress_bar.setValue(int(value))
        self.progress_label.setText(status_msg)

    def _on_program_download_finished(self, save_path):
        """程序下载完成处理"""
        try:
            # 检查是否是 CPU 版本的直接下载
            if save_path.endswith(".exe"):
                # 如果是exe文件,重命名为faster-whisper.exe
                os.rename(save_path, os.path.join(os.path.dirname(save_path), "faster-whisper.exe"))
                self._finish_program_installation()
            else:
                # GPU 版本需要解压
                self.progress_label.setText(self.tr("正在解压文件..."))

                # 创建并启动解压线程
                self.unzip_thread = UnzipThread(save_path, os.path.dirname(save_path))
                self.unzip_thread.finished.connect(self._finish_program_installation)
                self.unzip_thread.error.connect(self._on_unzip_error)
                self.unzip_thread.start()
                return  # 提前返回,等待解压完成

        except Exception as e:
            InfoBar.error(self.tr("安装失败"), str(e), duration=3000, parent=self)
            self._cleanup_installation()

    def _on_program_download_error(self, error):
        """程序下载错误处理"""
        InfoBar.error(self.tr("下载失败"), error, duration=3000, parent=self)
        FasterWhisperDownloadDialog.is_downloading = False
        self._set_all_download_buttons_enabled(True)
        self.program_download_btn.setEnabled(True)
        self.program_combo.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.progress_label.setText("")

    def _on_dialog_reject(self):
        """对话框关闭的资源清理。

        只做清理, 绝不调用 self.reject(): 本槽由 rejected 信号触发,
        而 reject() 会再次 emit rejected —— 之前在这里调 reject() 形成
        无限递归(信号槽里再 reject), 按 Esc 就可能直接崩掉进程。
        """
        if self.program_download_thread and self.program_download_thread.isRunning():
            self.program_download_thread.stop()
        if self.model_download_thread and self.model_download_thread.isRunning():
            self.model_download_thread.terminate()
        FasterWhisperDownloadDialog.is_downloading = False

    def closeEvent(self, event):
        """窗口关闭事件处理"""
        self._on_dialog_reject()
        super().closeEvent(event)

    def _download_model(self, row):
        """下载选中的模型"""
        if FasterWhisperDownloadDialog.is_downloading:
            InfoBar.warning(
                self.tr("下载进行中"),
                self.tr("请等待当前下载任务完成"),
                duration=3000,
                parent=self,
            )
            return

        FasterWhisperDownloadDialog.is_downloading = True
        self._set_all_download_buttons_enabled(False)

        model = FASTER_WHISPER_MODELS[row]
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.progress_label.setText(self.tr(f"正在下载 {model['label']} 模型..."))

        # 禁用当前行的下载按钮
        button_container = self.model_table.cellWidget(row, 3)
        download_btn = button_container.findChild(HyperlinkButton)
        if download_btn:
            download_btn.setEnabled(False)

        # 创建并启动下载线程，保存到类属性
        self.model_download_thread = ModelscopeDownloadThread(
            model["modelScopeLink"], os.path.join(str(_get_model_dir()), model["value"])
        )

        def _on_model_download_progress(value, msg):
            self.progress_bar.setValue(value)
            self.progress_label.setText(msg)

        def _on_model_download_finished():
            FasterWhisperDownloadDialog.is_downloading = False
            self._set_all_download_buttons_enabled(True)
            self._update_model_status()
            # 更新状态
            status_item = QTableWidgetItem(self.tr("已下载"))
            status_item.setForeground(Qt.green)  # type: ignore
            status_item.setTextAlignment(Qt.AlignCenter)  # type: ignore
            self.model_table.setItem(row, 2, status_item)

            # 更新下载按钮文本
            if download_btn:
                download_btn.setText(self.tr("重新下载"))
                download_btn.setEnabled(True)

            model = FASTER_WHISPER_MODELS[row]

            # 更新主设置对话框的模型选择（统一走 _rebuild_model_combo，
            # 重建期间屏蔽信号，避免把用户配置的模型静默改写落盘）
            if self.setting_widget:
                self.setting_widget._rebuild_model_combo()

            InfoBar.success(
                self.tr("下载成功"),
                self.tr(f"{model['label']} 模型已下载完成"),
                duration=3000,
                parent=self,
            )
            self.progress_bar.setVisible(False)
            self.progress_label.setText("")

        def _on_model_download_error(error):
            FasterWhisperDownloadDialog.is_downloading = False
            self._set_all_download_buttons_enabled(True)
            if download_btn:
                download_btn.setEnabled(True)

            InfoBar.error(self.tr("下载失败"), str(error), duration=3000, parent=self)
            self.progress_bar.setVisible(False)
            self.progress_label.setText("")

        self.model_download_thread.progress.connect(_on_model_download_progress)
        self.model_download_thread.download_finished.connect(_on_model_download_finished)
        self.model_download_thread.error.connect(_on_model_download_error)
        self.model_download_thread.start()

    def _set_all_download_buttons_enabled(self, enabled: bool):
        """设置所有下载按钮的启用状态"""
        # 设置程序下载按钮
        if hasattr(self, "program_download_btn"):
            self.program_download_btn.setEnabled(enabled)
            self.program_combo.setEnabled(enabled)

        # 设置所有模型下载按钮
        for row in range(self.model_table.rowCount()):
            button_container = self.model_table.cellWidget(row, 3)
            if button_container:
                download_btn = button_container.findChild(HyperlinkButton)
                if download_btn:
                    download_btn.setEnabled(enabled)

    def _open_model_folder(self):
        """打开模型文件夹"""
        model_dir = _get_model_dir()
        if os.path.exists(model_dir):
            # 根据操作系统打开文件夹
            open_folder(str(model_dir))

    def _choose_model_dir(self):
        """选择模型存放位置（例如复用旧版本已下载的模型目录）"""
        from PyQt5.QtWidgets import QFileDialog

        current = str(_get_model_dir())
        folder = QFileDialog.getExistingDirectory(
            self, self.tr("选择模型文件夹"), current
        )
        if not folder:
            return
        cfg.faster_whisper_model_dir.value = folder
        cfg.save()
        self.model_dir_value_label.setText(folder)
        # 重新检测各模型下载状态
        self._populate_model_table()
        self._refresh_setting_model_combo()
        InfoBar.success(
            self.tr("模型位置已更新"),
            self.tr("已重新识别该目录下的模型"),
            duration=3000,
            parent=self,
        )

    def _reset_model_dir(self):
        """恢复默认模型位置"""
        cfg.faster_whisper_model_dir.value = str(MODEL_PATH)
        cfg.save()
        self.model_dir_value_label.setText(str(MODEL_PATH))
        self._populate_model_table()
        self._refresh_setting_model_combo()

    def _refresh_setting_model_combo(self):
        """根据当前模型位置重建主设置界面的模型下拉框（委托页面统一逻辑）"""
        if self.setting_widget:
            self.setting_widget._rebuild_model_combo()

    def _open_program_folder(self):
        """打开程序文件夹"""
        bin_dir = _get_bin_dir()
        if os.path.exists(bin_dir):
            # 根据操作系统打开文件夹
            open_folder(str(bin_dir))

    def _finish_program_installation(self):
        """完成程序安装"""
        InfoBar.success(
            self.tr("安装完成"),
            self.tr("Faster Whisper 程序已安装成功"),
            duration=3000,
            parent=self,
        )
        self.accept()
        self._cleanup_installation()

    def _on_unzip_error(self, error_msg):
        """处理解压错误"""
        InfoBar.error(self.tr("安装失败"), error_msg, duration=3000, parent=self)
        self._cleanup_installation()

    def _cleanup_installation(self):
        """清理安装状态"""
        FasterWhisperDownloadDialog.is_downloading = False
        self._set_all_download_buttons_enabled(True)
        self.progress_bar.setVisible(False)
        self.progress_label.setText("")


class FasterWhisperSettingWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setup_ui()
        self._connect_signals()

    def showEvent(self, a0: QShowEvent) -> None:
        super().showEvent(a0)
        # 检查Faster Whisper模型是否存在
        is_faster_whisper_exists, _ = check_faster_whisper_exists()
        if not is_faster_whisper_exists:
            # 只提示不自动弹窗: 自动弹出下载对话框会打断操作
            # (尤其用户刚自定义过程序位置时), 下载入口在下方『模型管理』
            self.show_error_info(
                self.tr("当前程序位置未找到 Faster Whisper 程序，请点击『模型管理』下载或更改程序位置")
            )
        return

    def setup_ui(self):
        self.main_layout = QVBoxLayout(self)

        # 创建单向滚动区域和容器
        self.scrollArea = SingleDirectionScrollArea(orient=Qt.Vertical, parent=self)  # type: ignore
        self.scrollArea.setStyleSheet(
            "QScrollArea{background: transparent; border: none}"
        )

        self.container = QWidget(self)
        self.container.setStyleSheet("QWidget{background: transparent}")
        self.containerLayout = QVBoxLayout(self.container)

        self.setting_group = SettingCardGroup(
            self.tr("Faster Whisper 设置"), self
        )

        # 模型选择
        self.model_card = ComboBoxSettingCard(
            cfg.faster_whisper_model,
            FIF.ROBOT,
            self.tr("模型"),
            self.tr("选择 Faster Whisper 模型"),
            [model.value for model in FasterWhisperModelEnum],
            self.setting_group,
        )

        # 按当前模型目录过滤下拉框(未下载的模型移除; 全未下载时保留全量)
        self._rebuild_model_combo()

        # 创建管理模型卡片
        self.manage_model_card = HyperlinkCard(
            "",  # 无链接
            self.tr("管理模型"),
            FIF.DOWNLOAD,  # 使用下载图标
            self.tr("模型管理"),
            self.tr("下载或更新 Faster Whisper 模型"),
            self.setting_group,  # 添加到设置组
        )

        # 语言选择
        self.language_card = ComboBoxSettingCard(
            cfg.transcribe_language,
            FIF.LANGUAGE,
            self.tr("源语言"),
            self.tr("音视频中说话的语言，默认根据前30秒自动识别"),
            [lang.value for lang in TranscribeLanguageEnum],
            self.setting_group,
        )
        self.language_card.comboBox.setMaxVisibleItems(6)

        # 设备选择
        self.device_card = ComboBoxSettingCard(
            cfg.faster_whisper_device,
            FIF.IOT,
            self.tr("运行设备"),
            self.tr("模型运行设备"),
            ["cuda", "cpu"],
            self.setting_group,
        )
        # _, available_devices = check_faster_whisper_exists()
        # if "GPU" not in available_devices:
        #     self.device_card.comboBox.removeItem(0)

        # VAD设置组
        self.vad_group = SettingCardGroup(self.tr("VAD设置"), self)

        # VAD过滤开关
        self.vad_filter_card = SwitchSettingCard(
            FIF.CHECKBOX,
            self.tr("VAD过滤"),
            self.tr("过滤无人声语音片断，减少幻觉"),
            cfg.faster_whisper_vad_filter,
            self.vad_group,
        )

        # VAD阈值
        self.vad_threshold_card = DoubleSpinBoxSettingCard(
            cfg.faster_whisper_vad_threshold,
            FIF.VOLUME,  # type: ignore
            self.tr("VAD阈值"),
            self.tr("语音概率阈值，高于此值视为语音"),
            minimum=0.00,
            maximum=1.00,
            decimals=2,
            step=0.05,
        )

        # VAD方法
        self.vad_method_card = ComboBoxSettingCard(
            cfg.faster_whisper_vad_method,
            FIF.MUSIC,
            self.tr("VAD 方法"),
            self.tr(
                "检测人声的模型版本：silero 系列通用推荐（v5 最新最准），"
                "pyannote 适合多人对话但较慢，webrtc/auditok 简单但粗糙"
            ),
            [method.value for method in VadMethodEnum],
            self.vad_group,
        )

        # 其他设置组
        self.other_group = SettingCardGroup(self.tr("其他设置"), self)

        # 音频降噪
        self.ff_mdx_kim2_card = SwitchSettingCard(
            FIF.MUSIC,
            self.tr("人声分离"),
            self.tr("处理前使用MDX-Net降噪，分离人声和背景音乐"),
            cfg.faster_whisper_ff_mdx_kim2,
            self.other_group,
        )

        # 语义断句（词级时间戳输出）
        self.one_word_card = SwitchSettingCard(
            FIF.UNIT,
            self.tr("语义断句"),
            self.tr("转录时直接输出词级时间戳，配合 AI 按语义重新断句；关闭时由转录程序自行断句"),
            cfg.faster_whisper_one_word,
            self.other_group,
        )

        # 提示词
        self.prompt_card = LineEditSettingCard(
            cfg.faster_whisper_prompt,
            FIF.CHAT,
            self.tr("初始提示词"),
            self.tr(
                "只填名词/术语，逗号分隔（如：游戏解说, 吕布, GPU），"
                "别写完整句子——乱写会让模型顺着编造内容出错"
            ),
            "示例：游戏解说, 关键词: 吕布, 貂蝉, GPU",
            self.other_group,
        )

        # 添加模型设置组的卡片
        self.setting_group.addSettingCard(self.model_card)
        self.setting_group.addSettingCard(self.manage_model_card)
        self.setting_group.addSettingCard(self.device_card)
        self.setting_group.addSettingCard(self.language_card)

        # 添加VAD设置组的卡片
        self.vad_group.addSettingCard(self.vad_filter_card)
        self.vad_group.addSettingCard(self.vad_threshold_card)
        self.vad_group.addSettingCard(self.vad_method_card)

        # 添加其他设置的卡片
        self.other_group.addSettingCard(self.ff_mdx_kim2_card)
        self.other_group.addSettingCard(self.one_word_card)
        self.other_group.addSettingCard(self.prompt_card)

        # 将所有设置组添加到容器布局
        self.containerLayout.addWidget(self.setting_group)
        self.containerLayout.addWidget(self.vad_group)
        self.containerLayout.addWidget(self.other_group)
        self.containerLayout.addStretch(1)

        # 设置组件最小宽度
        self.model_card.comboBox.setMinimumWidth(200)
        self.device_card.comboBox.setMinimumWidth(200)
        self.language_card.comboBox.setMinimumWidth(200)
        self.vad_method_card.comboBox.setMinimumWidth(200)
        self.prompt_card.lineEdit.setMinimumWidth(200)

        # 设置滚动区域
        self.scrollArea.setWidget(self.container)
        self.scrollArea.setWidgetResizable(True)

        # 将滚动区域添加到主布局
        self.main_layout.addWidget(self.scrollArea)

    def _connect_signals(self):
        """连接信号"""
        self.manage_model_card.linkButton.clicked.connect(self._show_model_manager)
        self.vad_filter_card.checkedChanged.connect(self._on_vad_filter_changed)
        # 初始化 VAD 子项可用状态(打开页面时 VAD 若为关, 阈值/方法不应可点)
        self._on_vad_filter_changed(bool(cfg.faster_whisper_vad_filter.value))

    def _on_vad_filter_changed(self, checked: bool):
        """VAD过滤开关状态改变时的处理"""
        self.vad_threshold_card.setEnabled(checked)
        self.vad_method_card.setEnabled(checked)

    def _show_model_manager(self):
        """显示模型管理对话框"""
        dialog = FasterWhisperDownloadDialog(self.window(), self)
        dialog.exec_()
        # 关闭后立即刷新主页面状态：模型下拉重建 + 程序检测，
        # 用户在弹窗里选对目录/下载完成后无需重开软件或重新进入本页
        self._rebuild_model_combo()
        has_program, _ = check_faster_whisper_exists()
        if has_program:
            InfoBar.success(
                self.tr("程序加载正常"),
                self.tr("Faster Whisper 程序已就绪，可直接开始转录"),
                duration=3000,
                position=InfoBarPosition.BOTTOM,
                parent=self.window(),
            )

    def _rebuild_model_combo(self):
        """按当前模型目录重建模型下拉框（只留已下载的模型）。

        目录变更/首次构建共用：一个模型都没下载时保留全部选项，
        避免下拉框为空导致无法选择默认模型。
        """
        combo = self.model_card.comboBox
        current_value = cfg.faster_whisper_model.value
        model_map = {m["label"].lower(): m["value"] for m in FASTER_WHISPER_MODELS}
        model_dir = _get_model_dir()
        available = [
            enum_val
            for enum_val in FasterWhisperModelEnum
            if enum_val.value in model_map
            and (model_dir / model_map[enum_val.value] / "model.bin").exists()
        ]
        if not available:
            # 尚未下载任何模型: 保留全量选项, 转录前的预检查会引导下载
            available = list(FasterWhisperModelEnum)

        # 重建期间屏蔽信号: combo.clear() 会触发 currentIndexChanged(-1)，
        # qfluentwidgets 的 ComboBoxSettingCard 会把 None 经 OptionsValidator
        # "纠正"成第一个选项(TINY)并立即写盘 —— 用户配置的模型被静默改写。
        # 目标选择也在这里算好，恢复后再显式同步配置，杜绝中间态落盘。
        combo.blockSignals(True)
        try:
            combo.clear()
            self.model_card.optionToText = {e: e.value for e in available}
            for enum_val in available:
                combo.addItem(enum_val.value, userData=enum_val)
            if current_value in available:
                combo.setCurrentText(current_value.value)
            elif combo.count() > 0:
                combo.setCurrentIndex(0)
        finally:
            combo.blockSignals(False)

        target = (
            current_value if current_value in available else (available[0] if available else None)
        )
        if target is not None and cfg.get(cfg.faster_whisper_model) != target:
            cfg.set(cfg.faster_whisper_model, target)

    def show_error_info(self, error_msg):
        """显示错误信息"""
        InfoBar.error(
            title=self.tr("错误"),
            content=error_msg,
            parent=self.window(),
            duration=5000,
            position=InfoBarPosition.BOTTOM,
        )

    def check_faster_whisper_model(self):
        """检查选定的Faster Whisper模型是否存在

        Returns:
            bool: 如果模型存在且配置正确返回True，否则返回False
        """
        # 检查程序是否存在
        has_program, installed_versions = check_faster_whisper_exists()
        if not has_program:
            self.show_error_info(self.tr("Faster Whisper程序不存在，请先下载程序"))
            return False

        # GPU 设备与已装程序能力匹配: 只装了 CPU 版时提前拦截,
        # 避免等到转录开始才报 EnvironmentError
        if cfg.faster_whisper_device.value == "cuda" and "GPU" not in installed_versions:
            self.show_error_info(
                self.tr("运行设备选择了 GPU(cuda)，但当前程序位置只安装了 CPU 版程序，"
                        "请到『模型管理』下载 GPU 版，或将运行设备切换为 CPU")
            )
            return False

        model_value = cfg.faster_whisper_model.value.value
        # 检查模型配置是否存在
        model_config = next(
            (
                m
                for m in FASTER_WHISPER_MODELS
                if m["label"].lower() == model_value.lower()
            ),
            None,
        )
        if not model_config:
            self.show_error_info(self.tr("模型配置不存在"))
            return False

        model_path = _get_model_dir() / model_config["value"]
        model_files = model_path / "model.bin"
        # 唯一判据是 model.bin: 目录可能因下载中断/手工清理留下空壳,
        # 只查目录存在会误放行, 转录阶段才报难懂的底层错误
        if not model_files.exists():
            self.show_error_info(self.tr("模型文件不存在: ") + model_value)
            return False
        return True
