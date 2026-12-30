"""激活对话框 — 查看激活状态、复制机器码、输入激活码、跳转购买页"""

import threading
import webbrowser

from PyQt5.QtCore import Qt, QTimer
from qfluentwidgets import (
    BodyLabel,
    InfoBar,
    InfoBarPosition,
    LineEdit,
    MessageBox,
    MessageBoxBase,
    PushButton,
    ToolButton,
)
from qfluentwidgets import FluentIcon as FIF

from videocaptioner.core.activation import (
    FREE_DAILY_USES,
    WEBSITE_URL,
    ActivationInfo,
    ActivationStatus,
    activate,
    check_activation,
    consume_uses,
    deactivate,
    get_machine_code,
    task_quota,
)


class ActivationDialog(MessageBoxBase):
    """激活对话框（qfluentwidgets 风格）"""

    def __init__(self, parent=None):
        if parent is None:
            # MaskDialogBase 依赖 parent 计算几何尺寸，未指定时取当前活动窗口
            from PyQt5.QtWidgets import QApplication

            parent = QApplication.activeWindow()
        super().__init__(parent)
        self._activation_info = None
        self.widget.setMinimumWidth(460)
        self._setup_ui()
        # 接管 yesButton（默认连接了 accept），激活失败时不关闭对话框
        try:
            self.yesButton.clicked.disconnect()
        except (TypeError, RuntimeError):
            pass
        self.yesButton.clicked.connect(self._on_activate_clicked)
        self.cancelButton.setText("关闭")
        self._validator = None
        self._poll_timer = None
        # 激活请求在后台线程执行（含最长 5 秒在线验证），以下状态供轮询回 UI
        self._activating = False
        self._activate_done = False
        self._activate_result = None
        self._activate_timer = None
        self._refresh_status()

    def attach_validator(self, validator):
        """绑定在线验证器：验证完成前显示"正在连接"，完成后自动刷新状态。

        用于启动流程 —— 弹窗先立即出现，服务器结果由后台线程带回后
        无需用户做任何操作即可更新试用天数等信息。
        """
        self._validator = validator
        if validator is None:
            return
        if not validator.is_validated:
            self.status_label.setText("⏳ 正在连接验证服务器…")
            self.status_label.setStyleSheet("color: gray;")
            self._poll_timer = QTimer(self)
            self._poll_timer.timeout.connect(self._poll_validator)
            self._poll_timer.start(300)
        else:
            # 绑定时验证已完成（__init__ 里先 _refresh_status 后 attach 的窗口期）：
            # 直接刷新，避免弹窗停留本地旧状态
            self._refresh_status()

    def _poll_validator(self):
        """轮询后台验证是否完成，完成后停止轮询并刷新弹窗状态"""
        if self._validator is None:
            return
        if self._validator.is_validated:
            if self._poll_timer is not None:
                self._poll_timer.stop()
                self._poll_timer = None
            self._refresh_status()

    # ------------------------------------------------------------------ UI
    def _setup_ui(self):
        from PyQt5.QtWidgets import QHBoxLayout

        layout = self.viewLayout

        self.status_label = BodyLabel()
        self.status_label.setAlignment(Qt.AlignCenter)
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        # 政策说明（试用几天/到期后限制什么/激活后权益）
        self.hint_label = BodyLabel()
        self.hint_label.setAlignment(Qt.AlignCenter)
        self.hint_label.setWordWrap(True)
        self.hint_label.setStyleSheet("color: gray; font-size: 12px;")
        layout.addWidget(self.hint_label)

        # 机器码行
        code_row_layout = QHBoxLayout()
        self.machine_label = BodyLabel()
        self.machine_label.setStyleSheet("color: gray;")
        code_row_layout.addWidget(self.machine_label, 1)
        self.copy_btn = ToolButton(FIF.COPY)
        self.copy_btn.setToolTip("复制机器码")
        self.copy_btn.clicked.connect(self._copy_machine_code)
        code_row_layout.addWidget(self.copy_btn)
        layout.addLayout(code_row_layout)

        # 激活码输入
        self.code_input = LineEdit()
        self.code_input.setPlaceholderText("请输入激活码")
        self.code_input.setClearButtonEnabled(True)
        layout.addWidget(self.code_input)

        # 取消激活（仅已激活时显示）
        self.deactivate_btn = PushButton("取消激活")
        self.deactivate_btn.clicked.connect(self._on_deactivate_clicked)
        layout.addWidget(self.deactivate_btn, 0, Qt.AlignHCenter)

        # 底部按钮：购买 | 关闭 | 激活
        self.buy_btn = PushButton("购买激活码")
        self.buy_btn.clicked.connect(self._open_website)
        self.buttonLayout.insertWidget(0, self.buy_btn)

        self.yesButton.setText("激活")

    # -------------------------------------------------------------- 状态
    def _refresh_status(self):
        self._activation_info = check_activation()
        info = self._activation_info

        if info.status == ActivationStatus.ACTIVATED:
            self.status_label.setText(f"✅ 已激活 · {info.message}")
            self.status_label.setStyleSheet("color: #27AE60;")
            self.hint_label.setText("可直接输入新激活码升级或续费")
            self.code_input.setPlaceholderText("输入新激活码可升级")
            self.yesButton.setText("升级")
            self.buy_btn.setText("续费")
            self.deactivate_btn.show()
        elif info.status == ActivationStatus.TRIAL:
            self.status_label.setText(f"🔹 试用剩余 {info.trial_days_left} 天")
            self.status_label.setStyleSheet("color: #2980B9;")
            self.hint_label.setText(
                f"试用结束后进入免费模式：每天限 {FREE_DAILY_USES} 个任务\n"
                "购买激活码后不受限制"
            )
            self.deactivate_btn.hide()
        elif info.status == ActivationStatus.FREE:
            if info.free_uses_left == 0:
                self.status_label.setText(f"⛔ 今日次数已用完（每天 {FREE_DAILY_USES} 次）")
                self.status_label.setStyleSheet("color: #E74C3C;")
            else:
                self.status_label.setText(
                    f"免费版 · 今日剩余 {info.free_uses_left}/{info.max_daily_uses} 次"
                )
                self.status_label.setStyleSheet("color: #F39C12;")
            self.hint_label.setText(
                f"免费模式每天 {FREE_DAILY_USES} 次，明天自动重置\n购买激活码后不限次数、无限使用"
            )
            self.deactivate_btn.hide()
        else:
            self.status_label.setText(info.message or "试用已结束，请输入激活码")
            self.status_label.setStyleSheet("color: #E74C3C;")
            self.hint_label.setText("购买激活码后可无限使用全部功能")
            self.deactivate_btn.hide()

        # 机器码变化/旧激活数据异常等提示（不新增控件，避免改变原有布局）
        notice = getattr(info, "notice", "")
        if notice:
            self.hint_label.setText(f"{self.hint_label.text()}\n\n⚠ {notice}")
            self.hint_label.setStyleSheet("color: #E67E22; font-size: 12px;")
        else:
            self.hint_label.setStyleSheet("color: gray; font-size: 12px;")

        self.machine_label.setText(f"机器码: {info.machine_code}")

    # ------------------------------------------------------------ 槽函数
    def _on_activate_clicked(self):
        code = self.code_input.text().strip()
        if not code:
            InfoBar.warning("提示", "请输入激活码", duration=2500, parent=self,
                            position=InfoBarPosition.BOTTOM)
            return
        if self._activating:
            return

        # 激活含在线验证（最长等 5 秒），放后台线程执行，UI 保持响应
        self._activating = True
        self.yesButton.setEnabled(False)
        self.status_label.setText("⏳ 正在验证激活码…")
        self.status_label.setStyleSheet("color: gray;")
        self._activate_done = False
        self._activate_result = None

        def _work():
            try:
                self._activate_result = activate(code)
            except Exception as e:  # 后台线程兜底，保证 UI 一定能收到结果
                info = ActivationInfo()
                info.status = ActivationStatus.INVALID
                info.message = f"激活异常: {e}"
                self._activate_result = info
            self._activate_done = True

        threading.Thread(target=_work, daemon=True).start()
        self._activate_timer = QTimer(self)
        self._activate_timer.timeout.connect(self._poll_activate)
        self._activate_timer.start(200)

    def _poll_activate(self):
        """轮询后台激活线程，完成后在 UI 线程刷新结果"""
        if not self._activate_done:
            return
        self._activate_timer.stop()
        self._activating = False
        self.yesButton.setEnabled(True)
        result = self._activate_result
        self._refresh_status()
        if result.is_activated:
            InfoBar.success("激活成功", result.message, duration=4000, parent=self.window(),
                            position=InfoBarPosition.BOTTOM)
            self.accept()
        else:
            InfoBar.error("激活失败", result.message, duration=4000, parent=self,
                          position=InfoBarPosition.BOTTOM)

    def _on_deactivate_clicked(self):
        box = MessageBox("取消激活", "确定要取消激活吗？\n取消后需要重新输入激活码才能使用。", self.window())
        if box.exec():
            deactivate(get_machine_code())
            self._refresh_status()
            InfoBar.success("已取消激活", "下次启动需要重新输入激活码", duration=3000,
                            parent=self.window(), position=InfoBarPosition.BOTTOM)

    def _copy_machine_code(self):
        from PyQt5.QtWidgets import QApplication

        QApplication.clipboard().setText(self._activation_info.machine_code)
        InfoBar.success("已复制", "机器码已复制到剪贴板", duration=2000, parent=self,
                        position=InfoBarPosition.BOTTOM)

    def _open_website(self):
        webbrowser.open(WEBSITE_URL)

    def get_activation_info(self):
        return self._activation_info


def show_purchase_dialog(parent, title: str, content: str):
    """免费次数用尽等场景的购买提示弹窗"""
    box = MessageBox(title, content, parent)
    box.yesButton.setText("购买激活码")
    box.cancelButton.setText("关闭")
    if box.exec():
        webbrowser.open(WEBSITE_URL)


def ensure_task_allowed(parent=None, n: int = 1) -> bool:
    """任务启动守卫（按视频文件数计次）。

    已激活/试用中不限制；免费版剩余次数足够时扣减 n 次后放行；
    次数不足时弹购买提示并返回 False。
    批量入口需要"处理部分"语义时，请直接用 task_quota()/consume_uses()。

    Args:
        parent: 父窗口
        n: 本次要处理的文件数

    Returns:
        bool: 是否允许启动任务
    """
    quota = task_quota()
    if quota is None:
        return True
    if quota >= n:
        consume_uses(n)
        return True

    if quota <= 0:
        title = "今日次数已用完"
        content = (
            f"免费版每天可处理 {FREE_DAILY_USES} 个视频文件，明天自动重置。\n"
            "购买激活码后不限次数、无限使用。"
        )
    else:
        title = "今日剩余次数不足"
        content = (
            f"免费版今天还剩 {quota} 次，不足以处理 {n} 个文件。\n"
            "可减少文件数量分批处理；明天自动重置，或购买激活码。"
        )
    show_purchase_dialog(parent, title, content)
    return False
