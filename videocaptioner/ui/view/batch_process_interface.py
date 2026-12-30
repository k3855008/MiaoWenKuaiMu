import json
import os

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont
from PyQt5.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    Action,
    BodyLabel,
    ComboBox,
    InfoBar,
    InfoBarPosition,
    ProgressBar,
    PushButton,
    RoundMenu,
    SpinBox,
    TableWidget,
)
from qfluentwidgets import (
    FluentIcon as FIF,
)

from videocaptioner.config import CACHE_PATH
from videocaptioner.core.constant import (
    INFOBAR_DURATION_INFO,
    INFOBAR_DURATION_SUCCESS,
    INFOBAR_DURATION_WARNING,
)
from videocaptioner.core.entities import (
    BatchTaskStatus,
    BatchTaskType,
    SupportedAudioFormats,
    SupportedSubtitleFormats,
    SupportedVideoFormats,
)
from videocaptioner.core.utils.platform_utils import open_folder
from videocaptioner.ui.thread.batch_process_thread import (
    BatchProcessThread,
    BatchTask,
)


class BatchProcessInterface(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent=parent)
        self.setObjectName("batchProcessInterface")
        self.setWindowTitle(self.tr("批量处理"))
        self.setAcceptDrops(True)
        self.batch_thread = BatchProcessThread()

        # 队列持久化：列表落盘到 CACHE_PATH/batch_queue.json，
        # 重启后恢复（已完成的保留标记不再重跑，等待/失败的恢复为待处理）
        self._queue_file = CACHE_PATH / "batch_queue.json"

        self.init_ui()
        self.setup_connections()
        self._restore_queue()

    def init_ui(self):
        # 创建主布局
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(8)

        # 顶部控制区域
        top_layout = QHBoxLayout()
        top_layout.setSpacing(8)

        # 任务类型选择
        self.task_type_combo = ComboBox()
        self.task_type_combo.addItems([str(task_type) for task_type in BatchTaskType])
        self.task_type_combo.setCurrentText(str(BatchTaskType.FULL_PROCESS))

        # 任务类型说明
        self.task_type_descriptions = {
            str(BatchTaskType.TRANSCRIBE): self.tr("仅进行语音识别，生成字幕文件"),
            str(BatchTaskType.SUBTITLE): self.tr("对已有字幕进行语义断句、优化或翻译"),
            str(BatchTaskType.TRANS_SUB): self.tr("先转录再处理字幕，不合成视频"),
            str(BatchTaskType.FULL_PROCESS): self.tr("转录 → 字幕处理 → 合成视频"),
        }

        # 控制按钮
        self.add_file_btn = PushButton(self.tr("添加文件"), icon=FIF.ADD)
        self.start_all_btn = PushButton(self.tr("开始处理"), icon=FIF.PLAY)
        self.clear_btn = PushButton(self.tr("清空列表"), icon=FIF.DELETE)
        self.pause_btn = PushButton(self.tr("暂停"), icon=FIF.PAUSE)
        self.pause_btn.setEnabled(False)

        # 并发数：同时处理的任务数（1=串行）。转录/合成会占用 GPU，
        # 默认串行最稳；性能足够的机器可调高。
        try:
            from videocaptioner.ui.common.config import cfg

            self._cfg = cfg
            self._max_concurrent = int(cfg.batch_max_concurrent.value)
        except Exception:
            self._cfg = None
            self._max_concurrent = 1
        self.concurrency_label = BodyLabel(self.tr("并发数"))
        self.concurrency_spin = SpinBox()
        self.concurrency_spin.setRange(1, 4)
        self.concurrency_spin.setValue(self._max_concurrent)
        self.concurrency_spin.setFixedWidth(80)
        self.batch_thread.set_max_concurrent(self._max_concurrent)

        # 添加到顶部布局
        top_layout.addWidget(self.task_type_combo)
        top_layout.addWidget(self.concurrency_label)
        top_layout.addWidget(self.concurrency_spin)
        top_layout.addWidget(self.add_file_btn)
        top_layout.addWidget(self.clear_btn)

        top_layout.addStretch()
        top_layout.addWidget(self.pause_btn)
        top_layout.addWidget(self.start_all_btn)

        # 创建任务表格
        self.task_table = TableWidget()
        self.task_table.setColumnCount(3)
        self.task_table.setHorizontalHeaderLabels(["文件名", "进度", "状态"])

        # 设置表格样式
        self.task_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.task_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.task_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Fixed)
        self.task_table.setColumnWidth(1, 250)  # 进度条列宽
        self.task_table.setColumnWidth(2, 160)  # 状态列宽

        # 设置行高
        self.task_table.verticalHeader().setDefaultSectionSize(40)  # 设置默认行高

        # 设置表格边框
        self.task_table.setBorderVisible(True)
        self.task_table.setBorderRadius(12)

        # 设置表格不可编辑
        self.task_table.setEditTriggers(QTableWidget.NoEditTriggers)

        # 设置表格大小策略
        self.task_table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.task_table.setMinimumHeight(300)  # 设置最小高度

        # 连接双击信号
        self.task_table.doubleClicked.connect(self.on_table_double_clicked)

        # 添加到主布局
        main_layout.addLayout(top_layout)
        main_layout.addWidget(self.task_table)

        # 连接信号
        self.add_file_btn.clicked.connect(self.on_add_file_clicked)
        self.start_all_btn.clicked.connect(self.start_all_tasks)
        self.clear_btn.clicked.connect(self.clear_tasks)
        self.pause_btn.clicked.connect(self.on_pause_clicked)
        self.concurrency_spin.valueChanged.connect(self.on_concurrency_changed)
        self.task_type_combo.currentTextChanged.connect(self.on_task_type_changed)

    def setup_connections(self):
        # 批处理线程信号连接
        self.batch_thread.task_progress.connect(self.update_task_progress)
        self.batch_thread.task_error.connect(self.on_task_error)
        self.batch_thread.task_completed.connect(self.on_task_completed)
        self.batch_thread.state_changed.connect(self.on_batch_state_changed)

        # 表格右键菜单
        self.task_table.setContextMenuPolicy(Qt.CustomContextMenu)  # type: ignore
        self.task_table.customContextMenuRequested.connect(self.show_context_menu)

    def on_concurrency_changed(self, value: int):
        """并发数变更：应用到线程并持久化。"""
        self.batch_thread.set_max_concurrent(value)
        if self._cfg is not None:
            self._cfg.set(self._cfg.batch_max_concurrent, int(value))

    # ------------------- 队列持久化 -------------------

    def _save_queue(self):
        """把当前任务列表 + 任务类型落盘。任意增删/状态变化后调用。"""
        try:
            tasks = []
            for row in range(self.task_table.rowCount()):
                file_path = self.task_table.item(row, 0).toolTip()
                if not file_path:
                    continue
                status_text = self.task_table.item(row, 2).text()
                # RUNNING 恢复时无法续接，降级为 WAITING 重跑
                if status_text == str(BatchTaskStatus.RUNNING):
                    status_text = str(BatchTaskStatus.WAITING)
                tasks.append(
                    {"file_path": file_path, "status": status_text}
                )
            data = {
                "task_type": self.task_type_combo.currentText(),
                "tasks": tasks,
            }
            self._queue_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._queue_file.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            os.replace(tmp, self._queue_file)
        except Exception as e:
            # 持久化失败不影响主流程
            import logging

            logging.getLogger(__name__).warning(f"批量队列保存失败: {e}")

    def _restore_queue(self):
        """启动时恢复上次未跑完的批量队列。

        已完成 → 标记为已完成（开始时自动跳过，不重跑）；
        失败/等待 → 恢复为待处理，可直接点"开始处理"续跑；
        文件已不存在的条目丢弃。
        """
        try:
            if not self._queue_file.exists():
                return
            data = json.loads(self._queue_file.read_text(encoding="utf-8"))
            tasks = data.get("tasks") or []
            task_type = data.get("task_type")
            if task_type:
                try:
                    self.task_type_combo.setCurrentText(task_type)
                except Exception:
                    pass

            restored = 0
            skipped = 0
            for t in tasks:
                file_path = t.get("file_path", "")
                if not file_path or not os.path.exists(file_path):
                    skipped += 1
                    continue
                status = t.get("status", str(BatchTaskStatus.WAITING))
                self.add_task_to_table(file_path)
                row = self.task_table.rowCount() - 1
                item = self.task_table.item(row, 2)
                if status == str(BatchTaskStatus.COMPLETED):
                    item.setText(str(BatchTaskStatus.COMPLETED))
                    item.setForeground(QColor("#13A10E"))
                else:
                    item.setText(str(BatchTaskStatus.WAITING))
                restored += 1
            if restored:
                InfoBar.info(
                    title=self.tr("已恢复上次任务队列"),
                    content=self.tr(
                        f"恢复 {restored} 个任务"
                        + (f"，{skipped} 个文件已不存在被跳过" if skipped else "")
                        + "，点「开始处理」续跑"
                    ),
                    duration=INFOBAR_DURATION_INFO,
                    position=InfoBarPosition.TOP,
                    parent=self,
                )
            else:
                # 空队列文件直接清掉，避免每次启动都提示
                self._queue_file.unlink(missing_ok=True)
            self._refresh_pause_btn()
        except Exception as e:
            import logging

            logging.getLogger(__name__).warning(f"批量队列恢复失败: {e}")

    def on_pause_clicked(self):
        """暂停 / 继续 调度。"""
        if self.batch_thread.is_paused:
            self.batch_thread.resume()
        else:
            self.batch_thread.pause()

    def on_batch_state_changed(self, paused: bool):
        """同步暂停按钮的文案与图标。"""
        if paused:
            self.pause_btn.setText(self.tr("继续"))
            self.pause_btn.setIcon(FIF.PLAY)
            InfoBar.info(
                title=self.tr("已暂停"),
                content=self.tr("不再派发新任务，当前任务会继续跑完"),
                duration=INFOBAR_DURATION_INFO,
                position=InfoBarPosition.TOP,
                parent=self,
            )
        else:
            self.pause_btn.setText(self.tr("暂停"))
            self.pause_btn.setIcon(FIF.PAUSE)

    def _refresh_pause_btn(self):
        """根据是否还有未完成任务，决定暂停按钮是否可用。"""
        has_pending = any(
            self.task_table.item(r, 2).text()
            in (str(BatchTaskStatus.WAITING), str(BatchTaskStatus.RUNNING))
            for r in range(self.task_table.rowCount())
        )
        self.pause_btn.setEnabled(has_pending)
        if not has_pending and self.batch_thread.is_paused:
            self.batch_thread.resume()

    def on_add_file_clicked(self):
        task_type = self.task_type_combo.currentText()
        file_filter = ""
        if task_type in [
            BatchTaskType.TRANSCRIBE,
            BatchTaskType.TRANS_SUB,
            BatchTaskType.FULL_PROCESS,
        ]:
            # 获取所有支持的音视频格式
            audio_formats = [f"*.{fmt.value}" for fmt in SupportedAudioFormats]
            video_formats = [f"*.{fmt.value}" for fmt in SupportedVideoFormats]
            formats = audio_formats + video_formats
            file_filter = f"音视频文件 ({' '.join(formats)})"
        elif task_type == BatchTaskType.SUBTITLE:
            # 获取所有支持的字幕格式
            subtitle_formats = [f"*.{fmt.value}" for fmt in SupportedSubtitleFormats]
            file_filter = f"字幕文件 ({' '.join(subtitle_formats)})"

        files, _ = QFileDialog.getOpenFileNames(self, "选择文件", "", file_filter)
        if files:
            self.add_files(files)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event):
        files = [url.toLocalFile() for url in event.mimeData().urls()]
        self.add_files(files)

    def add_files(self, file_paths):
        task_type = BatchTaskType(self.task_type_combo.currentText())

        # 展开文件夹为其中的文件（最多 3 层深度）
        max_depth = 3
        expanded = []
        for path in file_paths:
            if os.path.isdir(path):
                for root, dirs, files in os.walk(path):
                    depth = root.replace(path, "").count(os.sep)
                    if depth >= max_depth:
                        dirs.clear()
                        continue
                    expanded.extend(os.path.join(root, f) for f in files)
            else:
                expanded.append(path)
        file_paths = expanded

        # 检查文件是否存在并收集不存在的文件
        non_existent_files = []
        valid_files = []
        for file_path in file_paths:
            if not os.path.exists(file_path):
                non_existent_files.append(os.path.basename(file_path))
            else:
                valid_files.append(file_path)

        # 如果有不存在的文件，显示警告
        if non_existent_files:
            InfoBar.warning(
                title="文件不存在",
                content=f"以下文件不存在：\n{', '.join(non_existent_files)}",
                duration=INFOBAR_DURATION_WARNING,
                position=InfoBarPosition.TOP,
                parent=self,
            )

        # 如果没有有效文件，直接返回
        if not valid_files:
            return

        # 对有效文件按文件名排序
        valid_files.sort(key=lambda x: os.path.basename(x).lower())

        # 列表为空时，按拖入的文件类型自动切换任务类型。
        # 旧判断要求 currentIndex()==0，而界面默认值是"全流程处理"，该条件
        # 实际永不成立 —— 结果拖入字幕文件仍按"全流程"过滤，被直接判为
        # 无效文件。这里改为按文件扩展名判断。
        if self.task_table.rowCount() == 0 and valid_files:
            first_file = valid_files[0].lower()
            is_subtitle = any(
                first_file.endswith(f".{fmt.value}") for fmt in SupportedSubtitleFormats
            )
            media_tasks = (
                BatchTaskType.TRANSCRIBE,
                BatchTaskType.TRANS_SUB,
                BatchTaskType.FULL_PROCESS,
            )
            if is_subtitle and task_type in media_tasks:
                self.task_type_combo.setCurrentText(str(BatchTaskType.SUBTITLE))
                task_type = BatchTaskType.SUBTITLE

        # 过滤文件类型
        valid_files = self.filter_files(valid_files, task_type)

        if not valid_files:
            InfoBar.warning(
                title="无效文件",
                content="请选择正确的文件类型",
                duration=INFOBAR_DURATION_WARNING,
                position=InfoBarPosition.TOP,
                parent=self,
            )
            return

        for file_path in valid_files:
            # 检查是否已存在相同任务
            exists = False
            for row in range(self.task_table.rowCount()):
                if self.task_table.item(row, 0).toolTip() == file_path:
                    exists = True
                    InfoBar.warning(
                        title="任务已存在",
                        content="任务已存在",
                        duration=INFOBAR_DURATION_WARNING,
                        position=InfoBarPosition.TOP_RIGHT,
                        parent=self,
                    )
                    break

            if not exists:
                self.add_task_to_table(file_path)

        self._refresh_pause_btn()
        self._save_queue()

    def filter_files(self, file_paths, task_type: BatchTaskType):
        valid_extensions = {}

        # 根据任务类型设置有效的扩展名
        if task_type in [
            BatchTaskType.TRANSCRIBE,
            BatchTaskType.TRANS_SUB,
            BatchTaskType.FULL_PROCESS,
        ]:
            valid_extensions = {f".{fmt.value}" for fmt in SupportedAudioFormats} | {
                f".{fmt.value}" for fmt in SupportedVideoFormats
            }
        elif task_type == BatchTaskType.SUBTITLE:
            valid_extensions = {f".{fmt.value}" for fmt in SupportedSubtitleFormats}

        return [
            f
            for f in file_paths
            if any(f.lower().endswith(ext) for ext in valid_extensions)
        ]

    def add_task_to_table(self, file_path):
        row = self.task_table.rowCount()
        self.task_table.insertRow(row)

        # 文件名
        file_name = QTableWidgetItem(os.path.basename(file_path))
        file_name.setToolTip(file_path)
        self.task_table.setItem(row, 0, file_name)

        # 进度条
        progress_bar = ProgressBar()
        progress_bar.setRange(0, 100)
        progress_bar.setValue(0)
        progress_bar.setFixedHeight(18)
        self.task_table.setCellWidget(row, 1, progress_bar)

        # 状态
        status = QTableWidgetItem(str(BatchTaskStatus.WAITING))
        status.setTextAlignment(Qt.AlignCenter)  # type: ignore
        status.setForeground(Qt.gray)  # type: ignore  # 设置字体颜色为灰色
        font = QFont()
        font.setBold(True)
        status.setFont(font)
        self.task_table.setItem(row, 2, status)

    def show_context_menu(self, pos):
        row = self.task_table.rowAt(pos.y())
        if row < 0:
            return

        menu = RoundMenu(parent=self)
        file_path = self.task_table.item(row, 0).toolTip()
        status = self.task_table.item(row, 2).text()

        start_action = Action(FIF.PLAY, "开始")
        start_action.triggered.connect(lambda: self.start_task(file_path))
        menu.addAction(start_action)

        cancel_action = Action(FIF.CLOSE, "取消")
        cancel_action.triggered.connect(lambda: self.cancel_task(file_path))
        menu.addAction(cancel_action)

        menu.addSeparator()
        open_folder_action = Action(FIF.FOLDER, "打开输出文件夹")
        open_folder_action.triggered.connect(lambda: self.open_output_folder(file_path))
        menu.addAction(open_folder_action)

        # 仅"等待中/处理中"禁止重复启动；失败与已完成的任务允许重跑
        if status in (str(BatchTaskStatus.WAITING), str(BatchTaskStatus.RUNNING)):
            start_action.setEnabled(False)

        menu.exec_(self.task_table.viewport().mapToGlobal(pos))

    def open_output_folder(self, file_path: str):
        # 各任务类型的产物都落在源文件所在目录，无需按类型分支判断
        open_folder(os.path.dirname(file_path))

    def update_task_progress(self, file_path: str, progress: int, status: str):
        for row in range(self.task_table.rowCount()):
            if self.task_table.item(row, 0).toolTip() == file_path:
                # 更新进度条
                progress_bar = self.task_table.cellWidget(row, 1)
                progress_bar.setValue(progress)
                # 更新状态
                self.task_table.item(row, 2).setText(status)
                break

    def on_task_error(self, file_path: str, error: str):
        for row in range(self.task_table.rowCount()):
            if self.task_table.item(row, 0).toolTip() == file_path:
                status_item = self.task_table.item(row, 2)
                status_item.setText(str(BatchTaskStatus.FAILED))
                status_item.setToolTip(error)
                break
        # 失败信息原先只写在 tooltip 里，用户很难发现。这里补一条提示，
        # 错误可能很长故截断展示，完整内容仍保留在 tooltip。
        short = error if len(error) <= 200 else error[:200] + "…"
        InfoBar.error(
            title=self.tr("任务失败"),
            content=f"{os.path.basename(file_path)}\n{short}",
            duration=INFOBAR_DURATION_WARNING,
                position=InfoBarPosition.TOP_RIGHT,
                parent=self,
            )
        self._refresh_pause_btn()
        self._save_queue()

    def on_task_completed(self, file_path: str):
        for row in range(self.task_table.rowCount()):
            if self.task_table.item(row, 0).toolTip() == file_path:
                self.task_table.item(row, 2).setText(str(BatchTaskStatus.COMPLETED))
                self.task_table.item(row, 2).setForeground(QColor("#13A10E"))
                break
        self._refresh_pause_btn()
        self._save_queue()

    def start_all_tasks(self):
        from videocaptioner.core.activation import (
            FREE_DAILY_USES,
            consume_uses,
            task_quota,
        )
        from videocaptioner.ui.components.activation_dialog import show_purchase_dialog

        # 检查是否有任务
        if self.task_table.rowCount() == 0:
            InfoBar.warning(
                title="无任务",
                content="请先添加需要处理的文件",
                duration=INFOBAR_DURATION_WARNING,
                position=InfoBarPosition.TOP,
                parent=self,
            )
            return

        # 收集等待处理的行（按视频文件数计次：每个文件 1 次）。
        # "今日次数不足"/"重复跳过"的行允许重试：前者在激活后/次日重置后恢复，
        # 后者在原任务结束后可重新入队。
        retryable = (
            str(BatchTaskStatus.WAITING),
            "今日次数不足",
            "重复跳过",
        )
        waiting_rows = [
            row
            for row in range(self.task_table.rowCount())
            if self.task_table.item(row, 2).text() in retryable
        ]
        if not waiting_rows:
            InfoBar.warning(
                title="无待处理任务",
                content="所有任务已经在处理或已完成",
                duration=INFOBAR_DURATION_WARNING,
                position=InfoBarPosition.TOP,
                parent=self,
            )
            return

        quota = task_quota()
        if quota is not None and quota <= 0:
            show_purchase_dialog(
                self.window(),
                "今日次数已用完",
                f"免费版每天可处理 {FREE_DAILY_USES} 个视频文件，明天自动重置。\n"
                "购买激活码后不限次数、无限使用。",
            )
            return

        # 先入队、后扣次：重复被拒的文件不消耗次数。
        started = 0
        consumed = 0
        for row in waiting_rows:
            file_path = self.task_table.item(row, 0).toolTip()
            if quota is not None and consumed >= quota:
                self.task_table.item(row, 2).setText("今日次数不足")
                continue
            task_type = BatchTaskType(self.task_type_combo.currentText())
            batch_task = BatchTask(file_path, task_type)
            if self.batch_thread.add_task(batch_task):
                started += 1
                if quota is not None:
                    consumed += 1
            else:
                # 同文件重复入队被拒绝：行内明确标注，不再显示假"等待中"
                self.task_table.item(row, 2).setText("重复跳过")
        if quota is not None and consumed > 0:
            consume_uses(consumed)

        if started == 0:
            InfoBar.warning(
                title="无待处理任务",
                content="所有任务已经在处理或已完成",
                duration=INFOBAR_DURATION_WARNING,
                position=InfoBarPosition.TOP,
                parent=self,
            )
            return

        remaining = len(waiting_rows) - started
        if quota is not None and remaining > 0:
            InfoBar.warning(
                title="今日次数不足",
                content=(
                    f"免费版今日仅剩 {quota} 次，已开始 {started} 个文件；"
                    "其余已标记，明日重置或购买激活码后可处理"
                ),
                duration=6000,
                position=InfoBarPosition.TOP,
                parent=self,
            )

        # 显示开始处理的提示
        InfoBar.success(
            title=self.tr("开始处理"),
            content=f"开始处理 {started} 个任务",
            duration=INFOBAR_DURATION_SUCCESS,
            position=InfoBarPosition.TOP,
            parent=self,
        )
        self._refresh_pause_btn()

    def start_task(self, file_path: str):
        # 激活守卫：免费版按文件数计次。与批量入口保持一致：先入队、后扣次，
        # 重复任务被拒不消耗免费次数
        from videocaptioner.core.activation import (
            FREE_DAILY_USES,
            consume_uses,
            task_quota,
        )
        from videocaptioner.ui.components.activation_dialog import show_purchase_dialog

        quota = task_quota()
        if quota is not None and quota <= 0:
            show_purchase_dialog(
                self.window(),
                "今日次数已用完",
                f"免费版每天可处理 {FREE_DAILY_USES} 个视频文件，明天自动重置。\n"
                "购买激活码后不限次数、无限使用。",
            )
            return

        # 显示开始处理的提示
        file_name = os.path.basename(file_path)
        InfoBar.success(
            title=self.tr("开始处理"),
            content=f"开始处理文件：{file_name}",
            duration=INFOBAR_DURATION_SUCCESS,
            position=InfoBarPosition.TOP,
            parent=self,
        )

        # 创建并添加单个任务
        task_type = BatchTaskType(self.task_type_combo.currentText())
        batch_task = BatchTask(file_path, task_type)
        if not self.batch_thread.add_task(batch_task):
            InfoBar.warning(
                title=self.tr("重复任务"),
                content=f"{file_name} 已在队列中或正在运行",
                duration=INFOBAR_DURATION_WARNING,
                position=InfoBarPosition.TOP,
                parent=self,
            )
            return

        # 入队成功才扣次
        if quota is not None:
            consume_uses(1)
        self._refresh_pause_btn()

    def cancel_task(self, file_path: str):
        self.batch_thread.stop_task(file_path)
        # 从表格中移除任务
        for row in range(self.task_table.rowCount()):
            if self.task_table.item(row, 0).toolTip() == file_path:
                self.task_table.removeRow(row)
                break
        self._refresh_pause_btn()
        self._save_queue()

    def clear_tasks(self):
        self.batch_thread.stop_all()
        self.on_batch_state_changed(False)
        self.task_table.setRowCount(0)
        self._refresh_pause_btn()
        # 清空列表 = 放弃整个队列，持久化文件一并删除
        try:
            self._queue_file.unlink(missing_ok=True)
        except OSError:
            pass

    def on_task_type_changed(self, task_type: str):
        # 显示任务类型说明
        description = self.task_type_descriptions.get(task_type, "")
        if description:
            InfoBar.info(
                title=task_type,
                content=description,
                duration=INFOBAR_DURATION_INFO,
                position=InfoBarPosition.BOTTOM,
                parent=self,
            )
        # 切换任务类型等于换一种批处理模式，旧的待处理列表不再适用，需要
        # 清空 —— 但必须明确告知，否则用户会以为任务"凭空消失"。
        if self.task_table.rowCount() > 0:
            count = self.task_table.rowCount()
            self.clear_tasks()
            InfoBar.warning(
                title=self.tr("任务列表已清空"),
                content=self.tr("切换任务类型会清空列表，已移除 {0} 个任务").format(
                    count
                ),
                duration=INFOBAR_DURATION_WARNING,
                position=InfoBarPosition.TOP,
                parent=self,
            )

    def closeEvent(self, event):
        self._save_queue()
        self.batch_thread.stop_all()
        super().closeEvent(event)

    def on_table_double_clicked(self, index):
        """处理表格双击事件"""
        row = index.row()
        file_path = self.task_table.item(row, 0).toolTip()
        self.open_output_folder(file_path)
