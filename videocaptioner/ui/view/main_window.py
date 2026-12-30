import os
import shutil

import psutil
from PyQt5.QtCore import QThread, QTimer, QUrl
from PyQt5.QtGui import QDesktopServices, QIcon
from PyQt5.QtWidgets import QApplication
from qfluentwidgets import FluentIcon as FIF
from qfluentwidgets import (
    FluentWindow,
    InfoBar,
    InfoBarPosition,
    MessageBox,
    NavigationItemPosition,
)

from videocaptioner.config import (
    ASSETS_PATH,
    DISPLAY_NAME,
    UPSTREAM_NOTICE,
    UPSTREAM_URL,
)
from videocaptioner.core.constant import INFOBAR_DURATION_FOREVER
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.thread.version_checker_thread import VersionChecker
from videocaptioner.ui.view.batch_process_interface import BatchProcessInterface
from videocaptioner.ui.view.home_interface import HomeInterface
from videocaptioner.ui.view.llm_logs_interface import LLMLogsInterface
from videocaptioner.ui.view.setting_interface import SettingInterface
from videocaptioner.ui.view.subtitle_style_interface import SubtitleStyleInterface

LOGO_PATH = ASSETS_PATH / "logo.png"


class MainWindow(FluentWindow):
    def __init__(self):
        super().__init__()
        self.initWindow()

        # 创建子界面
        self.homeInterface = HomeInterface(self)
        self.settingInterface = SettingInterface(self)
        self.subtitleStyleInterface = SubtitleStyleInterface(self)
        self.batchProcessInterface = BatchProcessInterface(self)
        self.llmLogsInterface = LLMLogsInterface(self)

        # 初始化版本检查器
        self.versionChecker = VersionChecker()
        self.versionChecker.newVersionAvailable.connect(self.onNewVersion)
        self.versionChecker.announcementAvailable.connect(self.onAnnouncement)

        self.versionThread = QThread()
        self.versionChecker.moveToThread(self.versionThread)
        self.versionThread.started.connect(self.versionChecker.perform_check)
        self.versionThread.start()

        # 初始化导航界面
        self.initNavigation()

        # 检查系统依赖（延迟到窗口显示后：InfoBar 按父窗口几何定位，
        # 未 show 时弹出位置不正确）
        QTimer.singleShot(0, self._check_ffmpeg)

    def initNavigation(self):
        """初始化导航栏"""
        # 添加导航项
        self.addSubInterface(self.homeInterface, FIF.HOME, self.tr("主页"))
        self.addSubInterface(self.batchProcessInterface, FIF.VIDEO, self.tr("批量处理"))
        self.addSubInterface(self.subtitleStyleInterface, FIF.FONT, self.tr("字幕样式"))
        self.addSubInterface(self.llmLogsInterface, FIF.HISTORY, self.tr("请求日志"))

        self.navigationInterface.addSeparator()

        # 激活与授权（常驻入口：查看状态/输入激活码/购买激活码）
        self.navigationInterface.addItem(
            routeKey="activation",
            text=self.tr("激活与授权"),
            icon=FIF.CERTIFICATE,
            onClick=self.onActivationDialog,
            position=NavigationItemPosition.BOTTOM,
        )

        # 在底部添加自定义小部件（开源声明：GPL-3.0 合规要求）
        self.navigationInterface.addItem(
            routeKey="upstream",
            text=self.tr("开源声明"),
            icon=FIF.INFO,
            onClick=self.onOpenSourceDialog,
            position=NavigationItemPosition.BOTTOM,
        )
        self.addSubInterface(
            self.settingInterface,
            FIF.SETTING,
            self.tr("设置"),
            NavigationItemPosition.BOTTOM,
        )

        # 设置默认界面
        self.switchTo(self.homeInterface)

    def switchTo(self, interface):
        self._base_title = interface.windowTitle() or self.tr(DISPLAY_NAME)
        # 标题带激活状态后缀（update_activation_title 维护），切页不丢
        self.setWindowTitle(self._base_title + getattr(self, "_activation_suffix", ""))
        self.stackedWidget.setCurrentWidget(interface, popOut=False)

    def update_activation_title(self, info=None):
        """窗口标题追加激活状态后缀（试用剩余 N 天/免费版/剩余 N 天）"""
        from videocaptioner.core.activation import ActivationStatus, check_activation

        if info is None:
            info = check_activation()
        if info.status == ActivationStatus.TRIAL:
            self._activation_suffix = f" - 试用剩余 {info.trial_days_left} 天"
        elif info.status == ActivationStatus.FREE:
            self._activation_suffix = " - 免费版"
        elif info.is_activated:
            self._activation_suffix = f" - {info.message}"
        else:
            self._activation_suffix = ""
        base = getattr(self, "_base_title", self.tr(DISPLAY_NAME))
        self.setWindowTitle(base + self._activation_suffix)

    def initWindow(self):
        """初始化窗口"""
        # 默认宽度: 刚好容纳字幕页顶部工具栏(保存 … 导入字幕 … 开始),
        # 右侧不留大片空白。
        # 依据: 截图逐像素测量 + 离屏渲染实测 —— 窗口 1165px 时"导入字幕"
        # 按钮右缘(x≈1016)距命令栏边界仅约 8px, 真实阈值约 1160px;
        # 离屏(字体略宽)测得命令栏需 975px, 换算窗口约 1204px, 两者校准
        # 后取 1180 留少量余量。旧值按屏幕 72% 取 1200~1400, 正是"偏宽、
        # 右侧留白多"的原因。屏幕更窄时收缩到可用宽度。
        # 注: "开始"按钮固定贴右, 永远可见; 最容易被挤出的是"导入字幕"。
        desktop = QApplication.desktop().availableGeometry()
        default_width = min(1180, desktop.width())
        self.resize(default_width, 800)
        # 最小宽度保持 1050: 允许用户在此基础上继续收窄(过窄时右侧按钮
        # 会被挤出, 属用户主动行为)
        self.setMinimumWidth(1050)
        self.setWindowIcon(QIcon(str(LOGO_PATH)))
        self.setWindowTitle(self.tr(DISPLAY_NAME))

        self.setMicaEffectEnabled(cfg.get(cfg.micaEnabled))

        # 设置窗口位置, 居中
        desktop = QApplication.desktop().availableGeometry()
        w, h = desktop.width(), desktop.height()
        self.move(w // 2 - self.width() // 2, h // 2 - self.height() // 2)

        # 注意：这里不提前 show()。子界面构建约需 2s，若提前显示会把
        # 启动简介页立即顶掉，露出空白窗口干等。由 main.py 在 MainWindow()
        # 构建完成后统一 show，简介页全程覆盖到界面就绪。

    def onActivationDialog(self):
        """激活与授权：查看状态、输入激活码、购买激活码"""
        from videocaptioner.core.activation import OnlineValidator
        from videocaptioner.ui.components.activation_dialog import ActivationDialog

        dialog = ActivationDialog(self)
        # 绑定全局验证器：启动期的在线验证若已完成/在途，弹窗状态能即时刷新
        dialog.attach_validator(OnlineValidator())
        dialog.exec()
        self.update_activation_title()

    def onOpenSourceDialog(self):
        """开源声明（GPL-3.0 合规）"""
        w = MessageBox(
            self.tr("开源声明"),
            self.tr(UPSTREAM_NOTICE),
            self,
        )
        w.yesButton.setText(self.tr("访问上游项目"))
        w.cancelButton.setText(self.tr("关闭"))
        if w.exec():
            QDesktopServices.openUrl(QUrl(UPSTREAM_URL))

    def onNewVersion(self, version, update_required, update_info, download_url):
        """新版本提示"""
        if update_required:
            title = "发现新版本, 需要更新"
            content = f"发现新版本 {version}\n\n" f"更新内容：\n{update_info}"
        else:
            title = "发现新版本"
            content = f"发现新版本 {version}\n\n{update_info}"

        w = MessageBox(title, content, self)
        w.yesButton.setText("立即更新")
        w.cancelButton.setText("稍后再说")

        if w.exec() or update_required:
            QDesktopServices.openUrl(QUrl(download_url))

        if update_required:
            self.homeInterface.setEnabled(False)
            self.batchProcessInterface.setEnabled(False)
            InfoBar.error(
                title="需要更新",
                content=self.tr("当前版本部分功能已被禁用。请尽快更新。"),
                isClosable=False,
                position=InfoBarPosition.BOTTOM,
                duration=-1,
                parent=self,
            )

    def onAnnouncement(self, content):
        """显示公告"""
        w = MessageBox("公告", content, self)
        w.yesButton.setText("我知道了")
        w.cancelButton.hide()
        w.exec()

    def closeEvent(self, event):
        # 关闭所有子界面：其中字幕界面会停止正在运行的线程及其线程池。
        # 线程池是非守护线程，若不显式释放会阻塞解释器退出，
        # 造成"关了窗口但进程还在后台残留"。
        for name in ("homeInterface", "batchProcessInterface"):
            widget = getattr(self, name, None)
            if widget is None:
                continue
            try:
                widget.close()
            except Exception:
                pass

        # 结束 ffmpeg 等子进程
        try:
            self.stop()
        except Exception:
            pass

        super().closeEvent(event)

        # 结束应用程序
        QApplication.quit()

        # 最后的保险: 解释器退出时会 join 所有非守护线程 —— 若 LLM 请求
        # 还在超时等待中(HTTP 超时可长达分钟级), 进程会挂着不出。此处
        # 已尽力完成清理(线程 stop、子进程清扫、队列持久化), 强制退出
        # 保证"关窗即进程消失"。日志逐条 flush、配置即时落盘, 无丢失风险。
        os._exit(0)

    def stop(self):
        # 结束本软件派生的所有子进程(ffmpeg / faster-whisper-xxl 等)。
        # 两轮清扫: 先 terminate 给子进程收尾机会, 超时未退的 kill;
        # 快照后等待确认, 避免"杀了但没死透"或子进程又派生新进程
        try:
            me = psutil.Process(os.getpid())
            for _ in range(2):
                children = me.children(recursive=True)
                if not children:
                    return
                for child in children:
                    try:
                        child.terminate()
                    except psutil.NoSuchProcess:
                        pass
                _, alive = psutil.wait_procs(children, timeout=2)
                for child in alive:
                    try:
                        child.kill()
                    except psutil.NoSuchProcess:
                        pass
                if not alive:
                    return
        except Exception:
            pass

    def _check_ffmpeg(self):
        """检查 FFmpeg 是否已安装"""
        if shutil.which("ffmpeg") is None:
            InfoBar.warning(
                self.tr("FFmpeg 未安装"),
                self.tr("软件处理音视频文件时需要 FFmpeg，请先安装"),
                duration=INFOBAR_DURATION_FOREVER,
                position=InfoBarPosition.BOTTOM,
                parent=self,
            )
