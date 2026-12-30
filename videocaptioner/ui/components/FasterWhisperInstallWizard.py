# coding:utf-8
"""转录组件一键安装向导。

新用户点"开始转录"时，若检测到 Faster-Whisper 加速程序和/或语音模型
未安装，弹出本向导：列出缺失项（按硬件自动选 GPU/CPU 版）、可选下载
位置（默认跟随软件安装位置 / 自定义根目录自动派生 models 与 bin）、
磁盘空间预检，同意后顺序下载+解压，完成后无感接续转录（调用方在
_precheck_faster_whisper 内模态等待，成功后原调用栈原地继续）。
"""

import os
import shutil
from collections import defaultdict
from pathlib import Path

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    HyperlinkButton,
    InfoBar,
    InfoBarPosition,
    MessageBoxBase,
    ProgressBar,
    PushButton,
    RadioButton,
    SubtitleLabel,
)

from videocaptioner.config import BIN_PATH, MODEL_PATH, _dir_writable
from videocaptioner.core.utils.logger import setup_logger
from videocaptioner.core.utils.platform_utils import get_disk_free_bytes
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.components.FasterWhisperSettingWidget import (
    FASTER_WHISPER_MODELS,
    FASTER_WHISPER_PROGRAMS,
    ModelscopeDownloadThread,
    UnzipThread,
    _get_bin_dir,
    _get_model_dir,
    check_faster_whisper_exists,
)
from videocaptioner.ui.thread.file_download_thread import FileDownloadThread

logger = setup_logger("install_wizard")

# 磁盘空间需求（字节）：仅程序本体（含 7z 包与解压后峰值的余量）。
# 模型体积按所选模型实际大小单独计入。
PROGRAM_ONLY_REQUIRED = {
    "GPU": 6 * 1024**3,   # 7z 1.35GB + 解压后约 4.5GB 的峰值余量
    "CPU": 512 * 1024**3, # 单文件 exe 78.7MB，取整留余量
}
# 默认模型口径（用于计算"所选模型超出默认口径"的补差）
DEFAULT_MODEL_BYTES = 1536 * 1024**2  # 1.5GB


def _find_model_entry() -> "dict | None":
    """按当前所选模型枚举匹配 FASTER_WHISPER_MODELS 条目（对齐
    _rebuild_model_combo 的 label.lower() 匹配规则），匹配不到返回 None
    （该模型无法自动下载，向导不处理，由转录报错兜底）"""
    model_map = {m["label"].lower(): m for m in FASTER_WHISPER_MODELS}
    enum_val = cfg.faster_whisper_model.value
    return model_map.get(str(enum_val.value).lower())


def get_missing_install_items() -> dict:
    """诊断转录组件缺失组合（预检查与向导共用，避免两处判定漂移）"""
    has_program, installed_versions = check_faster_whisper_exists()
    device = str(cfg.faster_whisper_device.value)
    gpu_mismatch = device == "cuda" and "GPU" not in installed_versions
    model_entry = _find_model_entry()
    model_missing = False
    if model_entry:
        model_missing = not (
            _get_model_dir() / model_entry["value"] / "model.bin"
        ).is_file()
    return {
        "program_missing": not has_program,
        "gpu_mismatch": gpu_mismatch,
        "model_missing": model_missing,
        "installed_versions": installed_versions,
        "model": model_entry,
    }


def choose_program_for_hardware() -> tuple:
    """按硬件自动选择要安装的加速程序版本。

    Returns:
        (program 条目, 是否检测到 NVIDIA 显卡, 显卡名列表)
    """
    from videocaptioner.ui.task_factory import _detect_nvidia_gpus

    has_nvidia, gpu_names = _detect_nvidia_gpus()
    want_type = "GPU" if has_nvidia else "CPU"
    program = next(p for p in FASTER_WHISPER_PROGRAMS if p["type"] == want_type)
    return program, has_nvidia, gpu_names


def _format_gb(num_bytes: float) -> str:
    return f"{num_bytes / 1024**3:.1f} GB"


class FasterWhisperInstallWizard(MessageBoxBase):
    """转录组件一键安装向导（确认 → 下载/解压 → 完成或失败）"""

    install_finished = pyqtSignal(bool)  # True=安装成功（预留非模态扩展）

    # 进程级"本会话不再自动弹"：用户取消/关闭向导后置位，
    # 重启软件恢复（先例：FasterWhisperDownloadDialog.is_downloading）
    session_dismissed: bool = False

    def __init__(self, parent, missing: dict):
        super().__init__(parent)
        self.widget.setMinimumWidth(560)
        self._missing = missing
        self.installed_ok = False
        self._user_cancelled = False
        self._stage = "confirm"  # confirm | program | unzip | model | failure
        self._steps: list = []   # 待执行步骤队列: program/unzip/model
        self._download_thread = None
        self._unzip_thread = None
        self._model_thread = None

        # 版本选择与硬件检测（_detect_nvidia_gpus 有进程级缓存，热路径秒回）
        self._program, self._has_nvidia, self._gpu_names = (
            choose_program_for_hardware()
        )
        # 自定义位置（仅内存，点"同意并安装"才落盘）
        self._use_custom = False
        self._pending_root = ""
        self._custom_writable = True
        self._disk_ok = True  # 磁盘空间预检是否放行（不足时禁用同意）

        self._setup_ui()
        self._refresh_confirm_content()
        self._show_confirm_view()

        # 接管 yesButton（MessageBoxBase 默认连接了 accept）
        try:
            self.yesButton.clicked.disconnect()
        except (TypeError, RuntimeError):
            pass
        self.yesButton.clicked.connect(self._on_yes_clicked)

    # ------------------------------------------------------------ UI 搭建
    def _setup_ui(self):
        self._stack = QStackedWidget(self)
        self._stack.addWidget(self._build_confirm_page())   # index 0
        self._stack.addWidget(self._build_progress_page())  # index 1
        self._stack.addWidget(self._build_failure_page())   # index 2
        self.viewLayout.addWidget(self._stack)

        self.cancelButton.clicked.disconnect()
        self.cancelButton.clicked.connect(self._on_cancel_clicked)

    def _build_confirm_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)

        layout.addWidget(SubtitleLabel("缺少转录组件", self))
        self.missing_list_label = BodyLabel("", self)
        self.missing_list_label.setWordWrap(True)
        layout.addWidget(self.missing_list_label)

        self.gpu_info_label = BodyLabel("", self)
        self.gpu_info_label.setStyleSheet("color: #919191;")
        self.gpu_info_label.setWordWrap(True)
        layout.addWidget(self.gpu_info_label)

        layout.addSpacing(8)
        layout.addWidget(BodyLabel("安装位置", self))

        self.default_radio = RadioButton("默认（跟随软件安装位置）", self)
        self.default_radio.setChecked(True)
        layout.addWidget(self.default_radio)
        self.default_paths_label = BodyLabel("", self)
        self.default_paths_label.setStyleSheet("color: #919191;")
        self.default_paths_label.setWordWrap(True)
        layout.addWidget(self.default_paths_label)

        custom_row = QHBoxLayout()
        self.custom_radio = RadioButton("自定义位置", self)
        custom_row.addWidget(self.custom_radio)
        custom_row.addStretch(1)
        self.choose_dir_btn = PushButton("选择文件夹", self)
        self.choose_dir_btn.clicked.connect(self._choose_custom_root)
        custom_row.addWidget(self.choose_dir_btn)
        layout.addLayout(custom_row)
        self.custom_paths_label = BodyLabel("未选择（安装到所选目录下的 models 与 bin 子目录）", self)
        self.custom_paths_label.setStyleSheet("color: #919191;")
        self.custom_paths_label.setWordWrap(True)
        layout.addWidget(self.custom_paths_label)

        layout.addSpacing(4)
        self.disk_label = BodyLabel("", self)
        self.disk_label.setWordWrap(True)
        layout.addWidget(self.disk_label)

        manager_row = QHBoxLayout()
        manager_row.addStretch(1)
        self.open_manager_btn = HyperlinkButton("", "去模型管理自选", parent=self)
        self.open_manager_btn.clicked.connect(self._on_open_manager_clicked)
        manager_row.addWidget(self.open_manager_btn)
        layout.addLayout(manager_row)

        self.default_radio.toggled.connect(self._on_location_changed)
        self.custom_radio.toggled.connect(self._on_location_changed)
        return page

    def _build_progress_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        self.step_label = SubtitleLabel("", self)
        layout.addWidget(self.step_label)
        self.progress_bar = ProgressBar(self)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)
        self.progress_status_label = BodyLabel("", self)
        self.progress_status_label.setStyleSheet("color: #919191;")
        self.progress_status_label.setWordWrap(True)
        layout.addWidget(self.progress_status_label)
        return page

    def _build_failure_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        self.failure_label = BodyLabel("", self)
        self.failure_label.setStyleSheet("color: #d13438;")
        self.failure_label.setWordWrap(True)
        layout.addWidget(self.failure_label)
        hint = BodyLabel(
            "点击「重试」重新检查并继续；加速程序压缩包未删除时将直接重试解压，不必重新下载。",
            self,
        )
        hint.setStyleSheet("color: #919191;")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        return page

    # ------------------------------------------------------------ 视图切换
    def _show_confirm_view(self):
        self._stage = "confirm"
        self._stack.setCurrentIndex(0)
        self.yesButton.setText("同意并安装")
        self.yesButton.setEnabled(True)
        self.yesButton.show()
        self.cancelButton.setText("暂不安装")
        self._refresh_disk_check()

    def _show_progress_view(self):
        self._stage = self._steps[0] if self._steps else "model"
        self._stack.setCurrentIndex(1)
        self.yesButton.hide()
        self.cancelButton.setText("取消")

    def _show_failure_view(self, message: str):
        self._stage = "failure"
        self._stack.setCurrentIndex(2)
        self.failure_label.setText(message)
        self.yesButton.setText("重试")
        self.yesButton.show()
        self.cancelButton.setText("关闭")

    # ------------------------------------------------------------ 确认态
    def _refresh_confirm_content(self):
        missing = self._missing
        lines = []
        if missing["program_missing"]:
            lines.append(
                f"• 加速程序：{self._program['label']}（约 {self._program['size']}）"
            )
        elif missing["gpu_mismatch"] and self._has_nvidia:
            lines.append(
                f"• GPU 加速组件：当前仅安装 CPU 版，将补装 {self._program['label']}"
                f"（约 {self._program['size']}）"
            )
        if missing["model_missing"] and missing["model"]:
            size_gb = int(missing["model"]["size"]) * 1024 / 1024**3
            lines.append(
                f"• 语音识别模型：{missing['model']['label']}（约 {size_gb:.1f} GB）"
            )
        self.missing_list_label.setText("\n".join(lines) or "暂无缺失项")

        if self._has_nvidia:
            gpu_text = "检测到显卡: " + "、".join(self._gpu_names[:2])
        else:
            gpu_text = "未检测到 NVIDIA 显卡，将安装 CPU 版程序"
        if missing["gpu_mismatch"] and not self._has_nvidia:
            gpu_text += "（当前设备设为 GPU 加速，确认后将自动切换为 CPU）"
        self.gpu_info_label.setText(gpu_text)

        self.default_paths_label.setText(
            f"模型: {MODEL_PATH}\n程序: {BIN_PATH}"
        )
        self._refresh_custom_preview()
        self._refresh_disk_check()

    def _on_location_changed(self):
        self._use_custom = self.custom_radio.isChecked()
        self._refresh_custom_preview()
        self._refresh_disk_check()

    def _choose_custom_root(self):
        start = self._pending_root or str(Path.home())
        root = QFileDialog.getExistingDirectory(self, "选择安装位置", start)
        if not root:
            return
        self._pending_root = root
        # 可写探针（含 mkdir 副作用，与启动播种行为一致）
        self._custom_writable = _dir_writable(Path(root) / "models") and _dir_writable(
            Path(root) / "bin"
        )
        self._refresh_custom_preview()
        self._refresh_disk_check()

    def _refresh_custom_preview(self):
        if self._pending_root:
            root = Path(self._pending_root)
            self.custom_paths_label.setText(
                f"模型: {root / 'models'}\n程序: {root / 'bin'}"
            )
        else:
            self.custom_paths_label.setText(
                "未选择（安装到所选目录下的 models 与 bin 子目录）"
            )

    def _target_dirs(self) -> tuple:
        """(模型目录, 程序目录) —— 按当前单选派生，未落盘"""
        if self._use_custom and self._pending_root:
            root = Path(self._pending_root)
            return root / "models", root / "bin"
        return Path(MODEL_PATH), Path(BIN_PATH)

    def _required_checks(self) -> list:
        """[(盘路径, 需求字节)] —— 仅统计本向导要安装的项，按盘聚合"""
        model = self._missing.get("model")
        checks = []
        need_program = self._missing["program_missing"] or self._missing["gpu_mismatch"]
        if need_program:
            checks.append((self._target_dirs()[1], PROGRAM_ONLY_REQUIRED[self._program["type"]]))
        if self._missing["model_missing"] and model:
            checks.append(
                (self._target_dirs()[0], int(model["size"]) * 1024 * 1.1)  # 10% 余量
            )
        groups = defaultdict(float)
        for path, need in checks:
            groups[str(Path(path).anchor or Path(path).drive)] += need
        return list(groups.items())

    def _refresh_disk_check(self):
        parts = []
        ok = True
        for anchor, need in self._required_checks():
            free = get_disk_free_bytes(anchor)
            if free is None:
                parts.append(f"{anchor} 剩余空间未知（需约 {_format_gb(need)}）")
                continue
            if free < need:
                ok = False
                parts.append(
                    f"{anchor} 剩余 {free / 1024**3:.1f} GB，本次安装约需 {_format_gb(need)}——空间不足"
                )
            else:
                parts.append(
                    f"{anchor} 剩余 {free / 1024**3:.1f} GB（本次安装约需 {_format_gb(need)}）"
                )
        self._disk_ok = ok
        self.disk_label.setText("；".join(parts))
        if not ok:
            self.disk_label.setStyleSheet("color: #d13438;")
        elif any("未知" in p for p in parts):
            self.disk_label.setStyleSheet("color: #e2b203;")
        else:
            self.disk_label.setStyleSheet("color: #13A10E;")
        self._update_yes_enabled()

    def _update_yes_enabled(self):
        if self._stage != "confirm":
            return
        enabled = self._disk_ok
        if self._use_custom:
            if not self._pending_root or not self._custom_writable:
                enabled = False
            if self._pending_root and not self._custom_writable:
                self.custom_paths_label.setText(
                    f"{Path(self._pending_root)} 不可写（可能位于 Program Files），请更换目录"
                )
        self.yesButton.setEnabled(enabled)

    def _on_yes_clicked(self):
        if self._stage == "confirm":
            self._on_confirm_clicked()
        elif self._stage == "failure":
            self._missing = get_missing_install_items()
            if not (
                self._missing["program_missing"]
                or self._missing["gpu_mismatch"]
                or self._missing["model_missing"]
            ):
                self._finish_success()
                return
            self._refresh_confirm_content()
            self._show_confirm_view()

    def _on_confirm_clicked(self):
        if self._use_custom:
            if not self._pending_root:
                InfoBar.warning("无法开始安装", "请先选择自定义位置", parent=self)
                return
            if not self._custom_writable:
                InfoBar.warning("无法开始安装", "所选目录不可写，请更换位置", parent=self)
                return

        model_dir, bin_dir = self._target_dirs()
        try:
            os.makedirs(str(bin_dir), exist_ok=True)
            os.makedirs(str(model_dir), exist_ok=True)
        except OSError as e:
            InfoBar.error("无法开始安装", f"目录创建失败: {e}", parent=self)
            return

        # 配置落盘（对齐 _reset_bin_dir/_reset_model_dir 的默认值语义）
        if self._use_custom:
            cfg.faster_whisper_bin_dir.value = str(bin_dir)
            cfg.faster_whisper_model_dir.value = str(model_dir)
        else:
            cfg.faster_whisper_bin_dir.value = ""
            cfg.faster_whisper_model_dir.value = str(MODEL_PATH)
        # 设备为 cuda 但无 N 卡：自动切回 CPU，避免装完 CPU 版后预检查仍失败
        if self._missing["gpu_mismatch"] and not self._has_nvidia:
            cfg.faster_whisper_device.value = "cpu"
        cfg.save()

        # 构建步骤队列：缺什么补什么
        self._steps = []
        if self._missing["program_missing"] or self._missing["gpu_mismatch"]:
            self._steps.append("program")
            if self._program["type"] == "GPU":
                self._steps.append("unzip")
        if self._missing["model_missing"] and self._missing["model"]:
            self._steps.append("model")
        if not self._steps:
            self._finish_success()
            return
        self._show_progress_view()
        self._run_next_step()

    def _on_open_manager_clicked(self):
        """去模型管理自选（嵌套模态），关闭后重查缺失"""
        from videocaptioner.ui.components.FasterWhisperSettingWidget import (
            FasterWhisperDownloadDialog,
        )

        dlg = FasterWhisperDownloadDialog(self, None)
        dlg.exec_()
        self._missing = get_missing_install_items()
        if not (
            self._missing["program_missing"]
            or self._missing["gpu_mismatch"]
            or self._missing["model_missing"]
        ):
            self._finish_success()
            return
        self._refresh_confirm_content()
        self._show_confirm_view()

    # ------------------------------------------------------------ 安装阶段
    def _run_next_step(self):
        if not self._steps:
            self._finish_success()
            return
        step = self._steps[0]
        if step == "program":
            self._start_program_download()
        elif step == "unzip":
            self._start_unzip()
        elif step == "model":
            self._start_model_download()

    def _pop_step(self) -> str:
        return self._steps.pop(0)

    def _start_program_download(self):
        self._pop_step()
        self._stage = "program"
        self.step_label.setText("① 下载加速程序")
        self.progress_bar.setValue(0)
        self.progress_status_label.setText(
            f"{self._program['label']}（约 {self._program['size']}），下载完成后"
            + ("将自动解压" if self._program["type"] == "GPU" else "即可使用")
        )
        _, bin_dir = self._target_dirs()
        save_path = Path(str(bin_dir)) / self._program["value"]
        save_path.parent.mkdir(parents=True, exist_ok=True)
        self._download_thread = FileDownloadThread(
            self._program["downloadLink"], str(save_path)
        )
        self._download_thread.progress.connect(self._on_program_progress)
        self._download_thread.download_finished.connect(self._on_program_finished)
        self._download_thread.error.connect(self._on_program_error)
        self._download_thread.start()

    def _on_program_progress(self, percent: float, msg: str):
        if self._stage != "program":
            return
        self.progress_bar.setValue(int(max(0, min(100, percent))))
        self.progress_status_label.setText(msg)

    def _on_program_finished(self):
        if self._stage != "program":
            return
        self._run_next_step()

    def _on_program_error(self, msg: str):
        if self._user_cancelled or self._stage != "program":
            return  # 人为取消后 FileDownloadThread 仍会补发 error，吞掉
        self._show_failure_view(f"加速程序下载失败：{msg}")

    def _start_unzip(self):
        self._pop_step()
        self._stage = "unzip"
        self.step_label.setText("② 解压加速程序")
        self.progress_bar.setValue(100)
        self.progress_status_label.setText("正在解压，约需一分钟，请耐心等待…")
        # 7z 子进程无协作取消，强杀会留半解压目录 —— 此阶段禁用取消
        self.cancelButton.setEnabled(False)
        self.cancelButton.setText("解压中…")
        _, bin_dir = self._target_dirs()
        zip_path = Path(str(bin_dir)) / self._program["value"]
        self._unzip_thread = UnzipThread(str(zip_path), str(bin_dir))
        self._unzip_thread.finished.connect(self._on_unzip_finished)
        self._unzip_thread.error.connect(self._on_unzip_error)
        self._unzip_thread.start()

    def _on_unzip_finished(self):
        if self._stage != "unzip":
            return
        self.cancelButton.setEnabled(True)
        self.cancelButton.setText("取消")
        self._run_next_step()

    def _on_unzip_error(self, msg: str):
        if self._stage != "unzip":
            return
        self.cancelButton.setEnabled(True)
        self.cancelButton.setText("取消")
        self._show_failure_view(
            f"解压失败：{msg}\n可能被杀毒软件拦截，请将安装目录加入信任后重试。"
        )

    def _start_model_download(self):
        self._pop_step()
        self._stage = "model"
        model = self._missing["model"]
        self.step_label.setText("③ 下载语音识别模型")
        self.progress_bar.setValue(0)
        size_gb = int(model["size"]) * 1024 / 1024**3
        self.progress_status_label.setText(
            f"{model['label']}（约 {size_gb:.1f} GB）"
        )
        model_dir, _ = self._target_dirs()
        target = Path(str(model_dir)) / model["value"]
        target.mkdir(parents=True, exist_ok=True)
        self._model_thread = ModelscopeDownloadThread(
            model["modelScopeLink"], str(target)
        )
        self._model_thread.progress.connect(self._on_model_progress)
        self._model_thread.download_finished.connect(self._on_model_finished)
        self._model_thread.error.connect(self._on_model_error)
        self._model_thread.start()

    def _on_model_progress(self, percent: int, msg: str):
        if self._stage != "model":
            return
        self.progress_bar.setValue(int(max(0, min(100, percent))))
        self.progress_status_label.setText(msg)

    def _on_model_finished(self):
        if self._stage != "model":
            return
        self._run_next_step()

    def _on_model_error(self, msg: str):
        if self._user_cancelled or self._stage != "model":
            return
        self._show_failure_view(f"模型下载失败：{msg}")

    # ------------------------------------------------------------ 取消/关闭
    def _on_cancel_clicked(self):
        self.reject()

    def reject(self):
        """取消/关闭：安装中停线程并清理半成品；未经完成关闭一律本会话不再自动弹"""
        if self._stage in ("program", "model", "unzip"):
            self._user_cancelled = True
            try:
                if self._download_thread is not None and self._download_thread.isRunning():
                    self._download_thread.stop()
            except RuntimeError:
                pass
            if self._stage == "model" and self._model_thread is not None:
                try:
                    if self._model_thread.isRunning():
                        self._model_thread.terminate()
                        self._model_thread.wait(2000)
                except RuntimeError:
                    pass
                # 残缺模型目录必须整目录删除（防残缺 model.bin 骗过存在性检查）
                try:
                    model = self._missing.get("model")
                    if model:
                        model_dir, _ = self._target_dirs()
                        shutil.rmtree(
                            Path(str(model_dir)) / model["value"], ignore_errors=True
                        )
                except OSError:
                    pass
        # 必须写类属性（进程级）：self.session_dismissed = True 会生成实例
        # 属性遮蔽类属性，下次新建向导实例时标记就丢了
        FasterWhisperInstallWizard.session_dismissed = True
        super().reject()

    # ------------------------------------------------------------ 完成
    def _finish_success(self):
        # 防"假成功"（如杀软静默删除 exe）：accept 前重查缺失
        missing = get_missing_install_items()
        if (
            missing["program_missing"]
            or missing["gpu_mismatch"]
            or missing["model_missing"]
        ):
            self._missing = missing
            self._show_failure_view(
                "安装未完成：组件安装后仍检测缺失，可能被安全软件拦截。"
                "请将安装目录加入白名单后重试。"
            )
            return
        self.installed_ok = True
        InfoBar.success(
            title="安装完成",
            content="转录组件已就绪，正在开始转录",
            duration=3000,
            position=InfoBarPosition.TOP,
            parent=self.window(),
        )
        self.install_finished.emit(True)
        self.accept()

    def exec_install(self) -> bool:
        """模态运行，返回是否安装成功"""
        self.exec_()
        return self.installed_ok
