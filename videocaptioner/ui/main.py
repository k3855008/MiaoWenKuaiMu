"""GUI entry point — launchable via `videocaptioner` (no args) or `python -m videocaptioner.ui.main`."""

import os
import platform
import sys

# 启动简介页配色（深色底 + 柔和绿，与品牌 logo 一致）
_SPLASH_BG = "#232427"
_SPLASH_GREEN = "#7FC8A0"
_SPLASH_TEXT = "#E8EAED"
_SPLASH_SUB = "#9AA0A6"

# 特色功能（简明扼要，启动页逐行列出）
_SPLASH_FEATURES = [
    "AI 语音转录 · 自动生成带时间轴字幕",
    "智能断句纠错 · 多语言翻译",
    "字幕一键合成视频 · 支持软字幕",
    "批量队列处理 · 全程自动",
]


def _build_splash_pixmap(resource_dir):
    """绘制启动简介页：logo + 一句话简介 + 特色功能列表（纯 QPainter，零额外依赖）。"""
    from PyQt5.QtCore import QRectF, Qt
    from PyQt5.QtGui import (
        QColor,
        QFont,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
        QPixmap,
    )
    from PyQt5.QtWidgets import QApplication

    W, H = 660, 470  # 逻辑尺寸
    dpr = 1.0
    try:
        screen = QApplication.primaryScreen()
        if screen is not None:
            dpr = max(1.0, float(screen.devicePixelRatio()))
    except Exception:
        pass

    pm = QPixmap(int(W * dpr), int(H * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)  # 外圈透明，QSplashScreen 按 alpha 裁出圆角窗口

    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)

    # —— 边框美化：圆角描边（柔和绿渐变细线）+ 顶部微光 ——
    radius = 14
    bg_path = QPainterPath()
    bg_path.addRoundedRect(QRectF(0, 0, W, H), radius, radius)
    p.fillPath(bg_path, QColor(_SPLASH_BG))

    border_path = QPainterPath()
    border_path.addRoundedRect(
        QRectF(1, 1, W - 2, H - 2).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius
    )
    grad = QLinearGradient(0, 0, W, H)
    grad.setColorAt(0.0, QColor(0x7F, 0xC8, 0xA0, 160))
    grad.setColorAt(0.5, QColor(0x7F, 0xC8, 0xA0, 40))
    grad.setColorAt(1.0, QColor(0x7F, 0xC8, 0xA0, 120))
    p.setPen(QPen(grad, 1.4))
    p.setBrush(Qt.NoBrush)
    p.drawPath(border_path)

    # 顶部一条极淡的绿色微光，弱化死板深色底
    glow = QLinearGradient(0, 0, 0, 90)
    glow.setColorAt(0.0, QColor(0x7F, 0xC8, 0xA0, 26))
    glow.setColorAt(1.0, QColor(0x7F, 0xC8, 0xA0, 0))
    glow_path = QPainterPath()
    glow_path.addRoundedRect(QRectF(2, 2, W - 4, 90), radius, radius)
    p.fillPath(glow_path, glow)

    # —— logo（logo 自带四字，不再重复画名称） ——
    logo_path = os.path.join(resource_dir, "assets", "logo.png")
    logo_size = 120
    top_y = 46
    if os.path.exists(logo_path):
        logo = QPixmap(logo_path)
        if not logo.isNull():
            logo = logo.scaled(
                logo_size,
                logo_size,
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
            p.drawPixmap(
                int((W - logo_size) / 2), top_y, logo_size, logo_size, logo
            )
    else:
        path = QPainterPath()
        path.addRoundedRect(QRectF((W - logo_size) / 2, top_y, logo_size, logo_size), 24, 24)
        p.fillPath(path, QColor(_SPLASH_GREEN))

    # —— 一句话简介 ——
    sub_font = QFont("Microsoft YaHei UI", 11)
    p.setFont(sub_font)
    p.setPen(QColor(_SPLASH_SUB))
    sub_y = top_y + logo_size + 16
    p.drawText(
        QRectF(0, sub_y, W, 26),
        Qt.AlignHCenter | Qt.AlignVCenter,
        "AI 视频字幕工作台 · 转录 优化 翻译 合成 一条龙",
    )

    # —— 分隔细线 ——
    line_y = sub_y + 40
    p.setPen(QPen(QColor(0x3A, 0x3D, 0x42), 1))
    p.drawLine(int(W * 0.18), line_y, int(W * 0.82), line_y)

    # —— 特色功能列表（绿色圆点 + 文字，居中排布） ——
    feat_font = QFont("Microsoft YaHei UI", 11)
    p.setFont(feat_font)
    fm = p.fontMetrics()
    dot_r = 3.5
    line_h = 36
    gap = 14  # 圆点与文字间距
    block_top = line_y + 14
    # 以「圆点+最长文字」整体水平居中
    max_tw = max(fm.width(t) for t in _SPLASH_FEATURES)
    total_w = dot_r * 2 + gap + max_tw
    left = (W - total_w) / 2
    for i, text in enumerate(_SPLASH_FEATURES):
        cy = block_top + i * line_h + line_h / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(_SPLASH_GREEN))
        p.drawEllipse(QRectF(left, cy - dot_r, dot_r * 2, dot_r * 2))
        p.setPen(QColor(_SPLASH_TEXT))
        p.drawText(
            QRectF(left + dot_r * 2 + gap, cy - line_h / 2, max_tw, line_h),
            Qt.AlignVCenter | Qt.AlignLeft,
            text,
        )

    # —— 底部启动提示 ——
    p.setFont(QFont("Microsoft YaHei UI", 8))
    p.setPen(QColor("#6B7075"))
    p.drawText(
        QRectF(0, H - 36, W, 22),
        Qt.AlignHCenter | Qt.AlignVCenter,
        "正在启动，请稍候…",
    )

    p.end()
    return pm


def _show_startup_error(detail: str):
    """启动期致命错误的兜底提示：简介页之后任何环节崩溃都给出可见信息，
    避免"简介页一闪就退"的无声闪退（用户完全无从得知原因）"""
    try:
        from PyQt5.QtWidgets import QMessageBox

        box = QMessageBox(
            QMessageBox.Critical,
            "启动失败",
            "软件启动时遇到错误，请把以下信息截图反馈：\n\n" + detail[-1500:],
        )
        box.exec_()
    except Exception:
        pass


def main():
    import json
    import traceback

    from PyQt5.QtCore import Qt, QTranslator
    from PyQt5.QtWidgets import QApplication, QSplashScreen

    # Qt platform plugin path（必须在 QApplication 之前设置）
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        plugin_path = os.path.join(sys._MEIPASS, "PyQt5", "Qt5", "plugins")
        _resource_dir = os.path.join(sys._MEIPASS, "resource")
    else:
        lib_folder = "Lib" if platform.system() == "Windows" else "lib"
        plugin_path = os.path.join(
            sys.prefix, lib_folder, "site-packages", "PyQt5", "Qt5", "plugins"
        )
        _resource_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            "resource",
        )
    os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = plugin_path

    # DPI：轻量读取原始 settings.json（只 import config，不碰 qfluentwidgets）
    dpi_scale = "Auto"
    try:
        from videocaptioner.config import SETTINGS_PATH

        _raw = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        _mw = _raw.get("MainWindow", {}) if isinstance(_raw, dict) else {}
        dpi_scale = str(_mw.get("DpiScale") or _mw.get("dpiScale") or "Auto")
    except Exception:
        pass

    if dpi_scale == "Auto":
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough  # type: ignore
        )
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)  # type: ignore
    else:
        os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
        os.environ["QT_SCALE_FACTOR"] = dpi_scale
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)  # type: ignore

    app = QApplication(sys.argv)
    app.setAttribute(Qt.AA_DontCreateNativeWidgetSiblings, True)  # type: ignore

    # ① 启动简介页立即显示（此处仅导入 PyQt5，点击图标后约 0.3s 即有画面），
    #    盖住 qfluentwidgets / 主窗口等重导入期（约 2~3s）
    early_splash = QSplashScreen(_build_splash_pixmap(_resource_dir))
    early_splash.setAttribute(Qt.WA_TranslucentBackground, True)  # 圆角外圈透出桌面
    early_splash.show()
    app.processEvents()

    # ② 重导入与初始化（期间品牌横幅持续显示）。
    #    任一环节崩溃都弹可见错误，而不是无声退出
    import contextlib
    import io
    import traceback as _traceback

    try:
        from videocaptioner.config import APP_NAME, TRANSLATIONS_PATH
        from videocaptioner.core.utils.cache import disable_cache, enable_cache
        from videocaptioner.core.utils.logger import setup_logger

        # Suppress qfluentwidgets ad（redirect_stdout 出错也会自动恢复 stdout，
        # 不会像手工 swap 那样把 stdout 留在已关闭的文件上）
        with contextlib.redirect_stdout(io.StringIO()):
            from qfluentwidgets import FluentTranslator

        from videocaptioner.ui.common.config import cfg
        from videocaptioner.ui.view.main_window import MainWindow
    except Exception:
        _show_startup_error(_traceback.format_exc())
        sys.exit(1)

    # Logger + global exception hook
    logger = setup_logger(APP_NAME)

    def exception_hook(exctype, value, tb):
        logger.error("".join(_traceback.format_exception(exctype, value, tb)))
        sys.__excepthook__(exctype, value, tb)

    sys.excepthook = exception_hook

    # Cache
    if cfg.get(cfg.cache_enabled):
        enable_cache()
    else:
        disable_cache()

    # i18n
    locale = cfg.get(cfg.language).value
    app.installTranslator(FluentTranslator(locale))
    my_translator = QTranslator()
    my_translator.load(str(TRANSLATIONS_PATH / f"{APP_NAME}_{locale.name()}.qm"))
    app.installTranslator(my_translator)

    # ③ 主窗口构建完成 → 显示并关闭简介页（简介页全程覆盖构建期，
    #    界面一出现就是完整的，不再有"空窗干等 2 秒"）
    try:
        w = MainWindow()
    except Exception:
        _show_startup_error(_traceback.format_exc())
        sys.exit(1)
    w.show()
    early_splash.finish(w)

    # ④ 激活检查：后台线程在线验证（不阻塞主线程），未激活（含试用中）每次启动弹激活窗
    from videocaptioner.core.activation import (
        OnlineValidator,
        check_activation,
        get_machine_code,
    )
    from videocaptioner.core.activation.validator import _load_activation_data
    from videocaptioner.ui.components.activation_dialog import ActivationDialog

    machine_code = get_machine_code()  # 双层缓存，热启动近乎瞬时
    data = _load_activation_data(machine_code)
    validator = OnlineValidator()
    validator.start_background_validation(
        machine_code, data.get("activation_code", "")
    )

    activation_info = check_activation()
    need_dialog = bool(data.get("deactivated_at")) or not activation_info.is_activated
    if need_dialog:
        # 弹窗立即出现；验证结果回来后弹窗内自动刷新（期间显示"正在连接"）
        dialog = ActivationDialog(w)
        dialog.attach_validator(validator)
        dialog.exec()
        activation_info = check_activation()  # 弹窗内可能已激活，重新取状态

    # 标题栏常驻显示激活状态（试用剩余 N 天/免费版/剩余 N 天）
    w.update_activation_title(activation_info)
    logger.info(
        "激活状态: status=%s, activated=%s, message=%s, notice=%s",
        activation_info.status.value,
        activation_info.is_activated,
        activation_info.message,
        activation_info.notice,
    )

    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
