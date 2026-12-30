import json
import math
import os
import platform
import re
from pathlib import Path
from typing import List, Optional, Tuple

from langdetect import LangDetectException, detect

from ..entities import SubtitleLayoutEnum
from ..utils.text_utils import is_mainly_cjk

# 多语言分词模式(支持词级和字符级语言)
_WORD_SPLIT_PATTERN = (
    r"[a-zA-Z\u00c0-\u00ff\u0100-\u017f']+"  # 拉丁字符(含扩展)
    r"|[\u0400-\u04ff]+"  # 西里尔字母(俄文)
    r"|[\u0370-\u03ff]+"  # 希腊字母
    r"|[\u0600-\u06ff]+"  # 阿拉伯文
    r"|[\u0590-\u05ff]+"  # 希伯来文
    r"|\d+"  # 数字
    r"|[\u4e00-\u9fff]"  # 中文
    r"|[\u3040-\u309f]"  # 日文平假名
    r"|[\u30a0-\u30ff]"  # 日文片假名
    r"|[\uac00-\ud7af]"  # 韩文
    r"|[\u0e00-\u0e7f][\u0e30-\u0e3a\u0e47-\u0e4e]*"  # 泰文
    r"|[\u0900-\u097f]"  # 天城文(印地语)
    r"|[\u0980-\u09ff]"  # 孟加拉文
    r"|[\u0e80-\u0eff]"  # 老挝文
    r"|[\u1000-\u109f]"  # 缅甸文
)


def handle_long_path(path: str) -> str:
    r"""Handle Windows long path limitation by adding \\?\ prefix.

    Args:
        path: Original file path

    Returns:
        Path with \\?\ prefix if needed (Windows only)
    """
    if (
        platform.system() == "Windows"
        and len(path) > 260
        and not path.startswith("\\\\?\\")
    ):
        return rf"\\?\{os.path.abspath(path)}"
    return path


def _parse_style_field(style_str: str, style_name: str, field_index: int) -> str:
    """从 ASS [V4+ Styles] 段解析指定样式的字段值。

    Args:
        style_str: 完整样式段文本
        style_name: 样式名(如 Default/Secondary)
        field_index: 字段下标(含 Name, 0-based; Fontsize=2, MarginV=21)

    Returns:
        字段值字符串; 样式不存在时抛 ValueError
    """
    prefix = f"Style: {style_name},"
    for line in style_str.splitlines():
        line = line.strip()
        if line.startswith(prefix):
            fields = line[len("Style: ") :].split(",")
            if len(fields) > field_index:
                return fields[field_index].strip()
    raise ValueError(f"Style '{style_name}' not found in style_str")


def _ensure_secondary_style(style_str: str) -> str:
    """确保 [V4+ Styles] 中存在 Secondary 样式行。

    双语字幕的其中一行会绑定到 Secondary 样式。若样式表中没有
    Secondary，多数渲染器会回退到 Default —— 两行于是共用同一个
    MarginV 重叠在一起，上下顺序交由渲染器的碰撞避让决定，方向
    不可控(时对时错)。缺失时从 Default 派生一条 Secondary(字号
    取 Default 的 0.7)，保证定位显式可控。
    """
    if "Style: Secondary," in style_str:
        return style_str

    out_lines = []
    derived = False
    for line in style_str.splitlines():
        out_lines.append(line)
        stripped = line.strip()
        if not derived and stripped.startswith("Style: Default,"):
            fields = stripped[len("Style: ") :].split(",")
            if len(fields) > 2:
                fields[0] = "Secondary"
                try:
                    fields[2] = str(max(int(float(fields[2]) * 0.7), 8))
                except (ValueError, TypeError):
                    pass
                out_lines.append("Style: " + ",".join(fields))
                derived = True
    return "\n".join(out_lines)


def _rewrite_style_margin(style_str: str, style_name: str, margin_v: int) -> str:
    """重写 [V4+ Styles] 中指定样式行的 MarginV 字段(index 21)。

    部分渲染器忽略 Dialogue 级 MarginV 覆盖, 两条双语字幕会落回
    同一样式 MarginV 靠碰撞堆叠分上下(方向失控)。直接改样式级
    MarginV 是所有渲染引擎都遵守的定位方式。
    """
    prefix = f"Style: {style_name},"
    out_lines = []
    for line in style_str.splitlines():
        stripped = line.strip()
        if stripped.startswith(prefix):
            fields = stripped[len("Style: ") :].split(",")
            if len(fields) > 21:
                fields[21] = str(margin_v)
                line = "Style: " + ",".join(fields)
        out_lines.append(line)
    return "\n".join(out_lines)


class ASRDataSeg:
    def __init__(
        self, text: str, start_time: int, end_time: int, translated_text: str = ""
    ):
        self.text = text
        self.translated_text = translated_text
        self.start_time = start_time
        self.end_time = end_time

    def to_srt_ts(self) -> str:
        """Convert to SRT timestamp format"""
        return f"{self._ms_to_srt_time(self.start_time)} --> {self._ms_to_srt_time(self.end_time)}"

    def to_lrc_ts(self) -> str:
        """Convert to LRC timestamp format"""
        return f"[{self._ms_to_lrc_time(self.start_time)}]"

    def to_ass_ts(self) -> Tuple[str, str]:
        """Convert to ASS timestamp format"""
        return self._ms_to_ass_ts(self.start_time), self._ms_to_ass_ts(self.end_time)

    @staticmethod
    def _ms_to_lrc_time(ms: int) -> str:
        """Convert milliseconds to LRC time format (MM:SS.cc)"""
        seconds = ms / 1000
        minutes, seconds = divmod(seconds, 60)
        return f"{int(minutes):02}:{seconds:.2f}"

    @staticmethod
    def _ms_to_srt_time(ms: int) -> str:
        """Convert milliseconds to SRT time format (HH:MM:SS,mmm)"""
        total_seconds, milliseconds = divmod(ms, 1000)
        minutes, seconds = divmod(total_seconds, 60)
        hours, minutes = divmod(minutes, 60)
        return f"{int(hours):02}:{int(minutes):02}:{int(seconds):02},{int(milliseconds):03}"

    @staticmethod
    def _ms_to_ass_ts(ms: int) -> str:
        """Convert milliseconds to ASS timestamp format (H:MM:SS.cc)"""
        total_seconds, milliseconds = divmod(ms, 1000)
        minutes, seconds = divmod(total_seconds, 60)
        hours, minutes = divmod(minutes, 60)
        centiseconds = int(milliseconds / 10)
        return f"{int(hours):01}:{int(minutes):02}:{int(seconds):02}.{centiseconds:02}"

    @property
    def transcript(self) -> str:
        """Return segment text"""
        return self.text

    def __str__(self) -> str:
        return f"ASRDataSeg({self.text}, {self.start_time}, {self.end_time})"


class ASRData:
    def __init__(self, segments: List[ASRDataSeg]):
        filtered_segments = [seg for seg in segments if seg.text and seg.text.strip()]
        filtered_segments.sort(key=lambda x: x.start_time)
        self.segments = filtered_segments

    def __iter__(self):
        return iter(self.segments)

    def __len__(self) -> int:
        return len(self.segments)

    def has_data(self) -> bool:
        """Check if there are any utterances"""
        return len(self.segments) > 0

    def _is_word_level_segment(self, segment: ASRDataSeg) -> bool:
        """判断单 segments是否为词级

        Args:
            segment: 待判断的字幕片段

        Returns:
            True 如果片段符合词级模式
        """
        text = segment.text.strip()

        # CJK语言: 1-2个字符
        if is_mainly_cjk(text):
            return len(text) <= 2

        # 非CJK语言（如英文）: 单个单词
        words = text.split()
        return len(words) == 1

    def is_word_timestamp(self) -> bool:
        """检查时间戳是否为词级(非句子级)

        词级判定标准:
        - 英文: 单个单词
        - CJK/亚洲语言: 1-2个字符
        - 允许20%误差容忍

        Returns:
            True 如果80%+的片段符合词级模式
        """
        if not self.segments:
            return False

        # 统计符合词级模式的片段数量
        word_level_count = sum(
            1 for seg in self.segments if self._is_word_level_segment(seg)
        )

        WORD_LEVEL_THRESHOLD = 0.8
        word_level_ratio = word_level_count / len(self.segments)

        return word_level_ratio >= WORD_LEVEL_THRESHOLD

    def split_to_word_segments(self) -> "ASRData":
        """将句子级字幕分割为词级字幕,并按音素估算分配时间戳

        时间戳分配基于音素估算(每4个字符约1个音素)

        Returns:
            修改后的ASRData实例
        """
        CHARS_PER_PHONEME = 4
        new_segments = []

        for seg in self.segments:
            text = seg.text
            duration = seg.end_time - seg.start_time

            # 使用统一的多语言分词模式
            words_list = list(re.finditer(_WORD_SPLIT_PATTERN, text))

            if not words_list:
                continue

            # 计算总音素数
            total_phonemes = sum(
                math.ceil(len(w.group()) / CHARS_PER_PHONEME) for w in words_list
            )
            time_per_phoneme = duration / max(total_phonemes, 1)

            # 为每个词分配时间戳
            current_time = seg.start_time
            for word_match in words_list:
                word = word_match.group()
                word_phonemes = math.ceil(len(word) / CHARS_PER_PHONEME)
                word_duration = int(time_per_phoneme * word_phonemes)

                word_end_time = min(current_time + word_duration, seg.end_time)
                new_segments.append(
                    ASRDataSeg(
                        text=word, start_time=current_time, end_time=word_end_time
                    )
                )
                current_time = word_end_time

        self.segments = new_segments
        return self

    def remove_punctuation(self) -> "ASRData":
        """Remove trailing Chinese punctuation (comma, period) from segments."""
        punctuation = r"[，。]"
        for seg in self.segments:
            seg.text = re.sub(f"{punctuation}+$", "", seg.text.strip())
            seg.translated_text = re.sub(
                f"{punctuation}+$", "", seg.translated_text.strip()
            )
        return self

    def save(
        self,
        save_path: str,
        ass_style: Optional[str] = None,
        layout: SubtitleLayoutEnum = SubtitleLayoutEnum.ORIGINAL_ON_TOP,
    ) -> None:
        """Save ASRData to file in specified format.

        Args:
            save_path: Output file path
            ass_style: ASS style string (optional, uses default if None)
            layout: Subtitle layout mode
        """
        save_path = handle_long_path(save_path)
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)

        if save_path.endswith(".srt"):
            self.to_srt(save_path=save_path, layout=layout)
        elif save_path.endswith(".txt"):
            self.to_txt(save_path=save_path, layout=layout)
        elif save_path.endswith(".vtt"):
            self.to_vtt(save_path=save_path, layout=layout)
        elif save_path.endswith(".json"):
            with open(save_path, "w", encoding="utf-8") as f:
                json.dump(self.to_json(), f, ensure_ascii=False, indent=2)
        elif save_path.endswith(".ass"):
            self.to_ass(save_path=save_path, style_str=ass_style, layout=layout)
        else:
            raise ValueError(f"Unsupported file extension: {save_path}")

    def to_txt(
        self,
        save_path=None,
        layout: SubtitleLayoutEnum = SubtitleLayoutEnum.ORIGINAL_ON_TOP,
    ) -> str:
        """Convert to plain text subtitle format (without timestamps)"""
        result = []
        for seg in self.segments:
            original = seg.text
            translated = seg.translated_text

            if layout == SubtitleLayoutEnum.ORIGINAL_ON_TOP:
                text = f"{original}\n{translated}" if translated else original
            elif layout == SubtitleLayoutEnum.TRANSLATE_ON_TOP:
                text = f"{translated}\n{original}" if translated else original
            elif layout == SubtitleLayoutEnum.ONLY_ORIGINAL:
                text = original
            else:  # ONLY_TRANSLATE
                text = translated if translated else original
            result.append(text)
        text = "\n".join(result)
        if save_path:
            save_path = handle_long_path(save_path)
            with open(save_path, "w", encoding="utf-8") as f:
                f.write("\n".join(result))
        return text

    def to_srt(
        self,
        layout: SubtitleLayoutEnum = SubtitleLayoutEnum.ORIGINAL_ON_TOP,
        save_path=None,
    ) -> str:
        """Convert to SRT subtitle format"""
        srt_lines = []
        for n, seg in enumerate(self.segments, 1):
            original = seg.text
            translated = seg.translated_text

            if layout == SubtitleLayoutEnum.ORIGINAL_ON_TOP:
                text = f"{original}\n{translated}" if translated else original
            elif layout == SubtitleLayoutEnum.TRANSLATE_ON_TOP:
                text = f"{translated}\n{original}" if translated else original
            elif layout == SubtitleLayoutEnum.ONLY_ORIGINAL:
                text = original
            else:  # ONLY_TRANSLATE
                text = translated if translated else original

            srt_lines.append(f"{n}\n{seg.to_srt_ts()}\n{text}\n")

        srt_text = "\n".join(srt_lines)
        if save_path:
            save_path = handle_long_path(save_path)
            with open(save_path, "w", encoding="utf-8") as f:
                f.write(srt_text)
        return srt_text

    def to_lrc(self, save_path=None) -> str:
        """Convert to LRC subtitle format (not supported)."""
        raise NotImplementedError("LRC format is not supported")

    def to_json(self) -> dict:
        """Convert to JSON format"""
        result_json = {}
        for i, segment in enumerate(self.segments, 1):
            result_json[str(i)] = {
                "start_time": segment.start_time,
                "end_time": segment.end_time,
                "original_subtitle": segment.text,
                "translated_subtitle": segment.translated_text,
            }
        return result_json

    def to_ass(
        self,
        style_str: Optional[str] = None,
        layout: SubtitleLayoutEnum = SubtitleLayoutEnum.ORIGINAL_ON_TOP,
        save_path: Optional[str] = None,
        video_width: int = 1280,
        video_height: int = 720,
    ) -> str:
        """Convert to ASS subtitle format

        Args:
            style_str: ASS style string (optional, uses default if None)
            layout: Subtitle layout mode
            save_path: Save path for ASS file (optional)
            video_width: Video width (default 1280)
            video_height: Video height (default 720)

        Returns:
            ASS format subtitle content
        """
        if not style_str:
            style_str = (
                "[V4+ Styles]\n"
                "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,"
                "Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,"
                "Alignment,MarginL,MarginR,MarginV,Encoding\n"
                "Style: Default,MicrosoftYaHei-Bold,40,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,-1,0,0,0,100,100,"
                "0,0,1,2,0,2,10,10,15,1\n"
                "Style: Secondary,MicrosoftYaHei-Bold,30,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,-1,0,0,0,100,100,"
                "0,0,1,2,0,2,10,10,15,1"
            )

        # 容错：layout 可能以字符串传入(旧配置/CLI)，统一归一化为枚举，
        # 否则比较失败会静默走错分支。
        if isinstance(layout, str):
            try:
                layout = SubtitleLayoutEnum(layout)
            except ValueError:
                layout = SubtitleLayoutEnum.ORIGINAL_ON_TOP

        # 解析样式参数并按布局重写两个样式的 MarginV(必须在
        # ass_content 组装之前, 否则改写的是没人用的局部变量):
        # - Default 恒为"屏幕上更靠上的那一行" = 贴底 MarginV + 副行字号×1.4
        # - Secondary 恒为"贴底那一行" = 样式原 MarginV
        # - 由 layout 决定哪段文本进 Default：译文在上→Default=译文；
        #   原文在上→Default=原文。位置规则恒定，只换内容，避免
        #   "选项名 / 注释 / 实际效果" 三者不一致。
        # 样式级 + Dialogue 级双写, 任何渲染引擎位置一致。
        # Secondary 样式缺失时补一条，否则两行会回退到同一 Default 样式、
        # 共用同一 MarginV 重叠，上下顺序失控。
        style_str = _ensure_secondary_style(style_str)

        # 行距来源(按优先级)：
        # 1) 样式表里 Default 与 Secondary 的 MarginV 差值 —— to_ass_string
        #    已把"副行字号×1.4 + 用户设置的主副字幕间距"写进 Default 的
        #    MarginV，这里直接采用，用户的间距设置才会生效；
        # 2) 两条 MarginV 相同(旧样式文件，无间距信息)时，回退到
        #    "副行字号×1.4" 自动公式，保证两行不重叠。
        try:
            default_mv = float(_parse_style_field(style_str, "Default", 21))
        except Exception:
            default_mv = 0.0
        try:
            secondary_mv = float(_parse_style_field(style_str, "Secondary", 21))
        except Exception:
            secondary_mv = default_mv
        try:
            sec_fontsize = float(_parse_style_field(style_str, "Secondary", 2))
        except Exception:
            sec_fontsize = 28.0

        if default_mv > secondary_mv:
            base_margin = int(secondary_mv)
            dual_offset = int(default_mv - secondary_mv)
        else:
            base_margin = int(default_mv)
            dual_offset = max(int(sec_fontsize * 1.4), 20)

        margin_map = {
            "Default": base_margin + dual_offset,  # 上方行
            "Secondary": base_margin,  # 贴底行
        }
        try:
            style_str = _rewrite_style_margin(
                style_str, "Default", margin_map["Default"]
            )
            style_str = _rewrite_style_margin(
                style_str, "Secondary", margin_map["Secondary"]
            )
        except Exception:
            pass

        ass_content = (
            "[Script Info]\n"
            "; Script generated by 妙文快幕\n"
            "ScriptType: v4.00+\n"
            f"PlayResX: {video_width}\n"
            f"PlayResY: {video_height}\n\n"
            f"{style_str}\n\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        )

        dialogue_template = "Dialogue: 0,{},{},{},,0,0,{},,{}\n"

        dual_template = "Dialogue: 0,{},{},{},,0,0,{},,{}\n"

        # 双语两行改用绝对定位 \pos 锚定：libass/VSFilter 对带 \pos 的字幕
        # 不做"碰撞避让"(collision detection)。否则两行 MarginV 靠得较近时
        # 会被判定为重叠，渲染器把后写的那行自动上移 —— 主副字幕间距越收紧
        # 越会上下颠倒，用户根本无法调小间距。
        # 坐标系即 PlayRes(video_width × video_height)。样式级 + 对话级
        # MarginV 仍然保留，作为极少数不解析 \pos 的渲染器的兜底。
        center_x = max(int(video_width), 1) // 2
        top_y = max(int(video_height) - (base_margin + dual_offset), 0)
        bottom_y = max(int(video_height) - base_margin, 0)
        top_tag = f"{{\\an2\\pos({center_x},{top_y})}}"
        bottom_tag = f"{{\\an2\\pos({center_x},{bottom_y})}}"

        for seg in self.segments:
            start_time, end_time = seg.to_ass_ts()
            # ASS uses \N for line breaks within dialogue
            original = seg.text.replace("\n", "\\N") if seg.text else ""
            translated = seg.translated_text.replace("\n", "\\N") if seg.translated_text else ""
            has_translation = bool(translated and translated.strip())

            if layout == SubtitleLayoutEnum.TRANSLATE_ON_TOP:
                if has_translation:
                    # 上行=译文(\pos 锚在上方)，下行=原文(贴底)
                    ass_content += dual_template.format(
                        start_time,
                        end_time,
                        "Default",
                        margin_map["Default"],
                        top_tag + translated,
                    )
                    ass_content += dual_template.format(
                        start_time,
                        end_time,
                        "Secondary",
                        margin_map["Secondary"],
                        bottom_tag + original,
                    )
                else:
                    ass_content += dialogue_template.format(
                        start_time, end_time, "Default", base_margin, original
                    )
            elif layout == SubtitleLayoutEnum.ORIGINAL_ON_TOP:
                if has_translation:
                    # 上行=原文(\pos 锚在上方)，下行=译文(贴底)
                    ass_content += dual_template.format(
                        start_time,
                        end_time,
                        "Default",
                        margin_map["Default"],
                        top_tag + original,
                    )
                    ass_content += dual_template.format(
                        start_time,
                        end_time,
                        "Secondary",
                        margin_map["Secondary"],
                        bottom_tag + translated,
                    )
                else:
                    ass_content += dialogue_template.format(
                        start_time, end_time, "Default", base_margin, original
                    )
            elif layout == SubtitleLayoutEnum.ONLY_ORIGINAL:
                ass_content += dialogue_template.format(
                    start_time, end_time, "Default", base_margin, original
                )
            else:  # ONLY_TRANSLATE
                text = translated if has_translation else original
                ass_content += dialogue_template.format(
                    start_time, end_time, "Default", base_margin, text
                )

        if save_path:
            save_path = handle_long_path(save_path)
            with open(save_path, "w", encoding="utf-8") as f:
                f.write(ass_content)
        return ass_content

    def to_vtt(
        self,
        save_path=None,
        layout: SubtitleLayoutEnum = SubtitleLayoutEnum.ORIGINAL_ON_TOP,
    ) -> str:
        """Convert to WebVTT subtitle format.

        Args:
            save_path: Optional save path
            layout: 双语字幕的上下排布方式（与 to_srt 保持一致）

        Returns:
            WebVTT format subtitle content
        """
        vtt_lines = ["WEBVTT", ""]
        for seg in self.segments:
            original = seg.text
            translated = seg.translated_text

            if layout == SubtitleLayoutEnum.ORIGINAL_ON_TOP:
                text = f"{original}\n{translated}" if translated else original
            elif layout == SubtitleLayoutEnum.TRANSLATE_ON_TOP:
                text = f"{translated}\n{original}" if translated else original
            elif layout == SubtitleLayoutEnum.ONLY_ORIGINAL:
                text = original
            else:  # ONLY_TRANSLATE
                text = translated if translated else original

            # SRT 时间戳用逗号，WebVTT 用点号
            timestamp = seg.to_srt_ts().replace(",", ".")
            vtt_lines.append(timestamp)
            vtt_lines.append(text)
            vtt_lines.append("")

        vtt_text = "\n".join(vtt_lines)
        if save_path:
            save_path = handle_long_path(save_path)
            with open(save_path, "w", encoding="utf-8") as f:
                f.write(vtt_text)
        return vtt_text

    def merge_segments(
        self, start_index: int, end_index: int, merged_text: Optional[str] = None
    ):
        """Merge segments from start_index to end_index (inclusive)."""
        if (
            start_index < 0
            or end_index >= len(self.segments)
            or start_index > end_index
        ):
            raise IndexError("Invalid segment index")
        merged_start_time = self.segments[start_index].start_time
        merged_end_time = self.segments[end_index].end_time
        if merged_text is None:
            merged_text = "".join(
                seg.text for seg in self.segments[start_index : end_index + 1]
            )
        merged_translated = " ".join(
            seg.translated_text for seg in self.segments[start_index : end_index + 1]
            if seg.translated_text
        )
        merged_seg = ASRDataSeg(merged_text, merged_start_time, merged_end_time,
                                translated_text=merged_translated)
        self.segments[start_index : end_index + 1] = [merged_seg]

    def merge_with_next_segment(self, index: int) -> None:
        """Merge segment at index with next segment."""
        if index < 0 or index >= len(self.segments) - 1:
            raise IndexError("Index out of range or no next segment to merge")
        current_seg = self.segments[index]
        next_seg = self.segments[index + 1]
        merged_text = f"{current_seg.text} {next_seg.text}"
        merged_translated = ""
        if current_seg.translated_text or next_seg.translated_text:
            merged_translated = f"{current_seg.translated_text} {next_seg.translated_text}".strip()
        merged_seg = ASRDataSeg(merged_text, current_seg.start_time, next_seg.end_time,
                                translated_text=merged_translated)
        self.segments[index] = merged_seg
        del self.segments[index + 1]

    def optimize_timing(self, threshold_ms: int = 1000) -> "ASRData":
        """Optimize subtitle display timing by adjusting adjacent segment boundaries.

        If gap between adjacent segments is below threshold, adjust the boundary
        to 3/4 point between them (reduces flicker).

        Args:
            threshold_ms: Time gap threshold in milliseconds (default 1000ms)

        Returns:
            Self for method chaining
        """
        if self.is_word_timestamp() or not self.segments:
            return self

        for i in range(len(self.segments) - 1):
            current_seg = self.segments[i]
            next_seg = self.segments[i + 1]
            time_gap = next_seg.start_time - current_seg.end_time

            if time_gap < threshold_ms:
                mid_time = (
                    current_seg.end_time + next_seg.start_time
                ) // 2 + time_gap // 4
                current_seg.end_time = mid_time
                next_seg.start_time = mid_time

        return self

    def __str__(self):
        return self.to_txt()

    @staticmethod
    def from_subtitle_file(
        file_path: str,
        layout: Optional[SubtitleLayoutEnum] = None,
    ) -> "ASRData":
        """Load ASRData from subtitle file.

        Args:
            file_path: Subtitle file path (supports .srt, .vtt, .ass, .json)
            layout: 该文件导出时使用的字幕布局。双语文件里"哪一行/哪个
                样式"是原文由布局决定，传入才能正确还原原文与译文；
                不传则沿用旧假设(首行/Default=原文)。

        Returns:
            Parsed ASRData instance

        Raises:
            FileNotFoundError: File does not exist
            ValueError: Unsupported file format
        """
        file_path_obj = Path(file_path)
        if not file_path_obj.exists():
            raise FileNotFoundError(f"File not found: {file_path_obj}")

        try:
            content = file_path_obj.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            content = file_path_obj.read_text(encoding="gbk")

        suffix = file_path_obj.suffix.lower()

        if suffix == ".srt":
            return ASRData.from_srt(content, layout=layout)
        elif suffix == ".vtt":
            if "<c>" in content:
                return ASRData.from_youtube_vtt(content)
            return ASRData.from_vtt(content, layout=layout)
        elif suffix == ".ass":
            # 部分文件扩展名为 .ass 但内容实为 SRT(如转录输出被重命名),
            # 仅凭扩展名解析会得到 0 段。先嗅探真实内容再选择解析器。
            if "[Script Info]" in content or "Dialogue:" in content:
                return ASRData.from_ass(content, layout=layout)
            return ASRData.from_srt(content, layout=layout)
        elif suffix == ".json":
            return ASRData.from_json(json.loads(content))
        else:
            raise ValueError(f"Unsupported file format: {suffix}")

    @staticmethod
    def from_json(json_data: dict) -> "ASRData":
        """Create ASRData from JSON data"""
        segments = []
        for i in sorted(json_data.keys(), key=int):
            segment_data = json_data[i]
            segment = ASRDataSeg(
                text=segment_data["original_subtitle"],
                translated_text=segment_data["translated_subtitle"],
                start_time=segment_data["start_time"],
                end_time=segment_data["end_time"],
            )
            segments.append(segment)
        return ASRData(segments)

    @staticmethod
    def from_srt(
        srt_str: str,
        layout: Optional[SubtitleLayoutEnum] = None,
    ) -> "ASRData":
        """Create ASRData from SRT format string.

        Uses language detection to distinguish between bilingual subtitles
        (original + translation) and multiline single-language subtitles.

        Args:
            srt_str: SRT format subtitle string
            layout: 导出该 SRT 时使用的布局。"译文在上"时首行是译文，
                其余布局首行是原文；不传则沿用旧假设(首行=原文)。

        Returns:
            Parsed ASRData instance
        """
        segments = []
        srt_time_pattern = re.compile(
            r"(\d{2}):(\d{2}):(\d{1,2})[.,](\d{3})\s-->\s(\d{2}):(\d{2}):(\d{1,2})[.,](\d{3})"
        )
        blocks = re.split(r"\n\s*\n", srt_str.strip())

        # Detect bilingual mode: all 4-line + 70% different languages
        def is_different_lang(block: str) -> bool:
            lines = block.splitlines()
            if len(lines) != 4:
                return False
            try:
                return detect(lines[2]) != detect(lines[3])
            except LangDetectException:
                return False

        all_four_lines = all(len(b.splitlines()) == 4 for b in blocks)
        is_bilingual = (
            all_four_lines and sum(map(is_different_lang, blocks[:50])) / min(len(blocks), 50) >= 0.7
        )

        # Process all blocks based on detected mode
        for block in blocks:
            lines = block.splitlines()
            if len(lines) < 3:
                continue

            match = srt_time_pattern.match(lines[1])
            if not match:
                continue

            time_parts = list(map(int, match.groups()))
            start_time = sum(
                [
                    time_parts[0] * 3600000,
                    time_parts[1] * 60000,
                    time_parts[2] * 1000,
                    time_parts[3],
                ]
            )
            end_time = sum(
                [
                    time_parts[4] * 3600000,
                    time_parts[5] * 60000,
                    time_parts[6] * 1000,
                    time_parts[7],
                ]
            )

            text_lines = lines[2:]
            if is_bilingual and len(text_lines) >= 2:
                # 哪一行是原文由导出布局决定：译文在上 → 首行是译文，
                # 否则首行是原文。固定按"首行=原文"解析会让"译文在上"
                # 的文件原文/译文互换。
                if layout == SubtitleLayoutEnum.TRANSLATE_ON_TOP:
                    original_text, translated_text = text_lines[1], text_lines[0]
                else:
                    original_text, translated_text = text_lines[0], text_lines[1]
                segments.append(
                    ASRDataSeg(original_text, start_time, end_time, translated_text)
                )
            elif len(text_lines) == 1:
                segments.append(ASRDataSeg(text_lines[0], start_time, end_time))
            else:
                # Multi-line subtitle: preserve line breaks with \n
                segments.append(ASRDataSeg("\n".join(text_lines), start_time, end_time))

        return ASRData(segments)

    @staticmethod
    def from_vtt(
        vtt_str: str,
        layout: Optional[SubtitleLayoutEnum] = None,
    ) -> "ASRData":
        """Create ASRData from VTT format string.

        Args:
            vtt_str: VTT format subtitle string
            layout: 导出该 VTT 时使用的布局。双语字幕按此还原原文/译文；
                None 或单语时整段作为原文。

        Returns:
            ASRData instance
        """
        segments = []
        # Split by blank lines, skip the WEBVTT header block
        blocks = vtt_str.strip().split("\n\n")
        # Find first block after header (skip WEBVTT line and any NOTE/STYLE blocks)
        content = []
        header_done = False
        for block in blocks:
            stripped = block.strip()
            if not header_done:
                if stripped.startswith("WEBVTT") or stripped.startswith("NOTE") or stripped.startswith("STYLE"):
                    continue
                header_done = True
            if stripped:
                content.append(stripped)

        # Support both HH:MM:SS.mmm and MM:SS.mmm (VTT allows omitting hours)
        timestamp_pattern = re.compile(
            r"(?:(\d{2}):)?(\d{2}):(\d{2})\.(\d{3})\s*-->\s*(?:(\d{2}):)?(\d{2}):(\d{2})\.(\d{3})"
        )

        for block in content:
            lines = block.split("\n")
            if not lines:
                continue

            # Find the timestamp line (could be first line or second if cue ID present)
            timestamp_line = None
            text_start = 0
            for i, line in enumerate(lines):
                if "-->" in line:
                    timestamp_line = line
                    text_start = i + 1
                    break

            if not timestamp_line:
                continue
            match = timestamp_pattern.match(timestamp_line.strip())
            if not match:
                continue

            groups = match.groups()
            time_parts = [int(g) if g is not None else 0 for g in groups]
            start_time = (
                time_parts[0] * 3600000 + time_parts[1] * 60000 +
                time_parts[2] * 1000 + time_parts[3]
            )
            end_time = (
                time_parts[4] * 3600000 + time_parts[5] * 60000 +
                time_parts[6] * 1000 + time_parts[7]
            )

            text_line = "\n".join(lines[text_start:])
            # Remove VTT inline tags: timestamps, <c>, <b>, <i>, <u>, <ruby>, etc.
            cleaned_text = re.sub(r"<\d{2}:\d{2}:\d{2}\.\d{3}>", "", text_line)
            cleaned_text = re.sub(r"</?[a-zA-Z][^>]*>", "", cleaned_text)
            cleaned_text = cleaned_text.strip()

            if not cleaned_text or cleaned_text == " ":
                continue

            # 双语 VTT(两行)：按导出布局还原原文/译文，保持与 SRT 一致
            text_lines = [t.strip() for t in cleaned_text.split("\n") if t.strip()]
            if layout is not None and len(text_lines) >= 2:
                if layout == SubtitleLayoutEnum.TRANSLATE_ON_TOP:
                    original_text, translated_text = text_lines[1], text_lines[0]
                else:
                    original_text, translated_text = text_lines[0], text_lines[1]
                segments.append(
                    ASRDataSeg(original_text, start_time, end_time, translated_text)
                )
            else:
                segments.append(ASRDataSeg(cleaned_text, start_time, end_time))

        return ASRData(segments)

    @staticmethod
    def from_youtube_vtt(vtt_str: str) -> "ASRData":
        """Create ASRData from YouTube VTT format with word-level timestamps.

        Args:
            vtt_str: YouTube VTT format subtitle string (contains <c> tags)

        Returns:
            Parsed ASRData with word-level segments
        """

        def parse_timestamp(ts: str) -> int:
            """Convert timestamp string to milliseconds"""
            h, m, s = ts.split(":")
            return int(float(h) * 3600000 + float(m) * 60000 + float(s) * 1000)

        def split_timestamped_text(text: str) -> List[ASRDataSeg]:
            """Extract word segments from timestamped text"""
            pattern = re.compile(r"<(\d{2}:\d{2}:\d{2}\.\d{3})>([^<]*)")
            matches = list(pattern.finditer(text))
            word_segments = []

            for i in range(len(matches) - 1):
                current_match = matches[i]
                next_match = matches[i + 1]

                start_time = parse_timestamp(current_match.group(1))
                end_time = parse_timestamp(next_match.group(1))
                word = current_match.group(2).strip()

                if word:
                    word_segments.append(ASRDataSeg(word, start_time, end_time))

            return word_segments

        segments = []
        blocks = re.split(r"\n\n+", vtt_str.strip())

        timestamp_pattern = re.compile(
            r"(\d{2}):(\d{2}):(\d{2}\.\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2}\.\d{3})"
        )
        for block in blocks:
            lines = block.strip().split("\n")
            if not lines:
                continue

            match = timestamp_pattern.match(lines[0])
            if not match:
                continue

            text = "\n".join(lines)

            timestamp_row = re.search(r"\n(.*?<c>.*?</c>.*)", block)
            if timestamp_row:
                text = re.sub(r"<c>|</c>", "", timestamp_row.group(1))
                block_start_time_string = (
                    f"{match.group(1)}:{match.group(2)}:{match.group(3)}"
                )
                block_end_time_string = (
                    f"{match.group(4)}:{match.group(5)}:{match.group(6)}"
                )
                text = f"<{block_start_time_string}>{text}<{block_end_time_string}>"

                word_segments = split_timestamped_text(text)
                segments.extend(word_segments)

        return ASRData(segments)

    @staticmethod
    def from_ass(
        ass_str: str,
        layout: Optional[SubtitleLayoutEnum] = None,
    ) -> "ASRData":
        """Create ASRData from ASS format string.

        Args:
            ass_str: ASS format subtitle string
            layout: 导出该 ASS 时使用的布局。双语 ASS 由 Default / Secondary
                两个样式分别承载原文与译文，"谁装哪段"取决于布局 ——
                "译文在上"时 Default 装译文，其余布局 Default 装原文。
                不传则沿用旧假设(Default=原文)。

        Returns:
            ASRData instance
        """
        segments = []
        ass_time_pattern = re.compile(
            r"Dialogue: \d+,(\d+:\d{2}:\d{2}\.\d{2}),(\d+:\d{2}:\d{2}\.\d{2}),(.*?),.*?,\d+,\d+,\d+,.*?,(.*?)$"
        )

        def parse_ass_time(time_str: str) -> int:
            """Convert ASS timestamp to milliseconds"""
            hours, minutes, seconds = time_str.split(":")
            seconds, centiseconds = seconds.split(".")
            return (
                int(hours) * 3600000
                + int(minutes) * 60000
                + int(seconds) * 1000
                + int(centiseconds) * 10
            )

        # 检查是否有翻译: 同时存在Default和Secondary样式
        has_default = "Dialogue:" in ass_str and ",Default," in ass_str
        has_secondary = ",Secondary," in ass_str
        has_translation = has_default and has_secondary
        # 布局决定 Default 样式承载的是原文还是译文：
        # 译文在上 → Default 装译文；原文在上(及其它) → Default 装原文。
        # 若按旧的固定假设(Default 恒为原文)解析，"译文在上"的文件会被
        # 反向读入 —— 原文与译文互换，合成时上下再次翻转。
        default_holds_original = layout != SubtitleLayoutEnum.TRANSLATE_ON_TOP
        temp_segments = {}

        for line in ass_str.splitlines():
            if line.startswith("Dialogue:"):
                match = ass_time_pattern.match(line)
                if match:
                    start_time = parse_ass_time(match.group(1))
                    end_time = parse_ass_time(match.group(2))
                    style = match.group(3).strip()
                    text = match.group(4)

                    text = re.sub(r"\{[^}]*\}", "", text)
                    text = text.replace("\\N", "\n")
                    text = text.strip()

                    if not text:
                        continue

                    if has_translation:
                        is_original = (style == "Default") == default_holds_original
                        time_key = f"{start_time}-{end_time}"
                        if time_key in temp_segments:
                            seg = temp_segments[time_key]
                            if is_original:
                                seg.text = text
                            else:
                                seg.translated_text = text
                            segments.append(seg)
                            del temp_segments[time_key]
                        else:
                            segment = ASRDataSeg(
                                text="", start_time=start_time, end_time=end_time
                            )
                            if is_original:
                                segment.text = text
                            else:
                                segment.translated_text = text
                            temp_segments[time_key] = segment
                    else:
                        segments.append(ASRDataSeg(text, start_time, end_time))

        for segment in temp_segments.values():
            segments.append(segment)

        return ASRData(segments)
