"""Subtitle style configurations"""

from dataclasses import dataclass

from videocaptioner.core.entities import SubtitleLayoutEnum


@dataclass
class RoundedBgStyle:
    """Rounded background subtitle style"""

    font_name: str = ""
    font_size: int = 52

    # 颜色配置（bg_color 只取 RGB；透明度由 bg_opacity 单独控制）
    bg_color: str = "#191919C8"  # 背景颜色
    text_color: str = "#FFFFFF"  # 文字颜色
    bg_opacity: int = 90  # 原文背景透明度（0-100）

    # 译文字幕（独立于原文；空值/0/-1 表示跟随原文对应设置）
    translated_font_name: str = ""  # 译文字体（空=跟随原文）
    translated_font_size: int = 0  # 译文字号（0=跟随原文）
    translated_text_color: str = ""  # 译文文字颜色（空=跟随原文）
    translated_bg_color: str = ""  # 译文背景颜色（空=跟随原文）
    translated_bg_opacity: int = -1  # 译文背景透明度（-1=跟随原文）

    # 圆角和间距
    corner_radius: int = 12  # 圆角半径
    padding_h: int = 28  # 水平内边距
    padding_v: int = 14  # 垂直内边距
    margin_bottom: int = 60  # 底部外边距
    line_spacing: int = 10  # 行间距（单块内多行之间的距离）
    dual_gap: int = 10  # 原文块与译文块之间的间距（可负值收紧）
    letter_spacing: int = 0  # 字符间距

    # 背景框加宽/加高（在文字自适应尺寸基础上额外增加的像素）
    bg_width_extra: int = 0
    bg_height_extra: int = 0

    # 字幕布局
    layout: SubtitleLayoutEnum = SubtitleLayoutEnum.ONLY_ORIGINAL

    def translated_font(self) -> tuple[str, int]:
        """译文字体回退解析：(font_name, font_size)"""
        return (
            self.translated_font_name or self.font_name,
            self.translated_font_size or self.font_size,
        )

    def translated_colors(self) -> tuple[str, str, int]:
        """译文颜色回退解析：(text_color, bg_color, bg_opacity)"""
        return (
            self.translated_text_color or self.text_color,
            self.translated_bg_color or self.bg_color,
            self.translated_bg_opacity if self.translated_bg_opacity >= 0 else self.bg_opacity,
        )
