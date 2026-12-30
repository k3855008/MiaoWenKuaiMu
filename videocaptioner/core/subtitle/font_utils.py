"""Font discovery and loading utilities"""

import os
from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional, Union

from fontTools.ttLib import TTFont
from PIL import ImageFont

from videocaptioner.config import APPDATA_PATH, FONTS_PATH
from videocaptioner.core.utils.logger import setup_logger

FontType = Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]

logger = setup_logger("subtitle.font")


def _get_font_family_name(
    font_path: Path, font_index: int = 0, prefer_chinese: bool = False
) -> Optional[str]:
    """Extract font family name from font file (cross-platform)

    prefer_chinese=True 时优先返回简体中文名(langID=0x0804,
    如"微软雅黑"/"黑体"), 无中文名时回退英文名。
    """
    try:
        font = TTFont(str(font_path), fontNumber=font_index)
        name_table = font.get("name")
        if not name_table:
            return None

        def _pick(name_ids, lang_ids):
            """按 nameID 与 langID 优先级取第一个非空名"""
            for name_id in name_ids:
                for lang_id in lang_ids:
                    for record in name_table.names:
                        if (
                            record.nameID == name_id
                            and record.platformID == 3
                            and record.langID == lang_id
                        ):
                            try:
                                value = record.toUnicode()
                                if value and value.strip():
                                    return value.split(",")[0].strip()
                            except Exception:
                                continue
            return None

        all_lang = None  # 任意语言兜底
        if prefer_chinese:
            cn = _pick([16, 1], [0x0804])
            if cn:
                return cn
            all_lang = _pick([16, 1], None)
            return all_lang

        en = _pick([16, 1], [0x0409])
        if en:
            return en
        all_lang = _pick([16, 1], None)
        return all_lang
    except Exception as e:
        logger.debug(f"Failed to parse font {font_path.name} (index={font_index}): {e}")
        return None


@lru_cache(maxsize=1)
def get_builtin_fonts() -> tuple[Dict[str, str], ...]:
    """Get built-in fonts list with actual family names"""
    builtin_fonts = []

    if FONTS_PATH.exists():
        for font_file in FONTS_PATH.glob("*.[ot]tf*"):
            family_name = _get_font_family_name(font_file)
            if family_name:
                builtin_fonts.append({"name": family_name, "path": str(font_file)})
                logger.debug(f"Built-in font: {font_file.name} -> {family_name}")
            else:
                display_name = font_file.stem
                builtin_fonts.append({"name": display_name, "path": str(font_file)})
                logger.debug(
                    f"Cannot get family name for {font_file.name}, using filename"
                )

    return tuple(builtin_fonts)


_FONTS_DISK_CACHE = APPDATA_PATH / "fonts_cache.json"


def _scan_font_dirs() -> list:
    """返回待扫描的字体目录列表"""
    if os.name == "nt":
        win_dir = os.environ.get("WINDIR", r"C:\Windows")
        return [
            Path(win_dir) / "Fonts",
            Path.home() / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts",
        ]
    return [
        Path("/usr/share/fonts"),
        Path.home() / ".fonts",
    ]


def _fonts_signature() -> list:
    """字体目录轻量签名（文件名+mtime+size），缓存失效判断用"""
    sig = []
    for font_dir in _scan_font_dirs():
        if not font_dir.is_dir():
            continue
        for font_file in font_dir.glob("*"):
            if font_file.suffix.lower() not in (".ttf", ".ttc", ".otf"):
                continue
            try:
                st = font_file.stat()
                sig.append([font_file.name, int(st.st_mtime), st.st_size])
            except OSError:
                continue
    return sorted(sig)


def _load_fonts_cache() -> Optional[tuple]:
    """命中磁盘缓存则返回字体列表, 否则 None（任何异常都回退全量扫描）"""
    import json

    try:
        if not _FONTS_DISK_CACHE.exists():
            return None
        data = json.loads(_FONTS_DISK_CACHE.read_text(encoding="utf-8"))
        if data.get("sig") != _fonts_signature():
            return None
        fonts = data.get("fonts") or []
        return tuple(dict(f) for f in fonts)
    except Exception as e:
        logger.debug(f"Fonts disk cache load failed: {e}")
        return None


def _save_fonts_cache(fonts: tuple) -> None:
    import json

    try:
        _FONTS_DISK_CACHE.parent.mkdir(parents=True, exist_ok=True)
        _FONTS_DISK_CACHE.write_text(
            json.dumps({"sig": _fonts_signature(), "fonts": list(fonts)},
                       ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception as e:
        logger.debug(f"Fonts disk cache save failed: {e}")


@lru_cache(maxsize=1)
def get_system_fonts() -> tuple[Dict[str, str], ...]:
    """扫描系统字体目录, 返回 {name: family名, path: 文件路径} 列表。

    Windows 扫描 %WINDIR%/Fonts(系统级) 与用户级字体目录;
    family 名用 fontTools 从字体文件内 name 表解析(与 PIL 按
    family 名查找不同, 该方式不受文件名不匹配影响)。

    全量扫描耗时约 3s(上千字体文件逐个解析 name 表), 因此结果
    持久化到 APPDATA/fonts_cache.json, 字体目录签名(mtime+size)
    未变化时直接读缓存, 热启动近乎瞬时。
    """
    # 磁盘缓存快路径
    cached = _load_fonts_cache()
    if cached is not None:
        return cached

    system_fonts = []
    seen_families = set()

    for font_dir in _scan_font_dirs():
        if not font_dir.is_dir():
            continue
        for font_file in font_dir.glob("*"):
            if font_file.suffix.lower() not in (".ttf", ".ttc", ".otf"):
                continue
            en_name = _get_font_family_name(font_file)
            if not en_name:
                continue
            cn_name = _get_font_family_name(font_file, prefer_chinese=True)
            display_name = cn_name or en_name
            if display_name in seen_families:
                continue
            seen_families.add(display_name)
            system_fonts.append(
                {
                    "name": display_name,
                    "path": str(font_file),
                    "ename": en_name,
                    "cname": cn_name,
                }
            )

    result = tuple(system_fonts)
    _save_fonts_cache(result)
    return result


@lru_cache(maxsize=64)
def get_font(size: int, font_name: str = "") -> FontType:
    """Get font object (built-in fonts first, then system fonts)"""
    if font_name:
        builtin_fonts = get_builtin_fonts()
        for builtin in builtin_fonts:
            if builtin["name"] == font_name:
                try:
                    font = ImageFont.truetype(builtin["path"], size)
                    logger.debug(f"Loaded built-in font: '{font_name}'")
                    return font
                except Exception as e:
                    logger.warning(f"Failed to load built-in font: {e}")
                    break

        # 系统字体: 按 family->文件路径 映射加载
        # (PIL 按 family 名直接查找在 Windows 上基本失败, 必须用路径)
        # 兼容三种名字: 显示名(中文优先)/英文名/中文名
        for sys_font in get_system_fonts():
            if font_name in (sys_font["name"], sys_font.get("ename"), sys_font.get("cname")):
                try:
                    font = ImageFont.truetype(sys_font["path"], size)
                    logger.debug(f"Loaded system font: '{font_name}'")
                    return font
                except Exception as e:
                    logger.warning(f"Failed to load system font '{font_name}': {e}")
                    break

        try:
            font = ImageFont.truetype(font_name, size)
            logger.debug(f"Loaded font by name: '{font_name}'")
            return font
        except (OSError, IOError):
            logger.warning(f"Cannot load font '{font_name}', using fallback")

    fallback_fonts = [f["name"] for f in get_builtin_fonts()]
    fallback_fonts.extend(
        [
            "PingFang SC",
            "Hiragino Sans GB",
            "Microsoft YaHei",
            "SimHei",
            "Arial Unicode MS",
            "Arial",
            "Helvetica",
        ]
    )

    for fallback in fallback_fonts:
        try:
            font = ImageFont.truetype(fallback, size)
            logger.debug(f"Using fallback font: '{fallback}'")
            return font
        except Exception:
            continue

    logger.warning("All fallback fonts failed, using default")
    return ImageFont.load_default()


@lru_cache(maxsize=128)
def get_ass_to_pil_ratio(font_name: str) -> float:
    """
    Get ASS to PIL font size conversion ratio

    ASS uses Windows line height (usWinAscent + usWinDescent),
    PIL uses em square (unitsPerEm).

    For Noto Sans SC: ratio = 1.448
    This means: PIL_size = ASS_size / 1.448

    Returns:
        Conversion ratio (typically 1.4-1.5 for CJK fonts)
    """
    # Find font file
    font_path = None
    for ext in [".ttf", ".otf", ".ttc"]:
        candidates = list(FONTS_PATH.glob(f"**/{font_name}*{ext}"))
        if candidates:
            font_path = candidates[0]
            break

    if not font_path:
        candidates = list(FONTS_PATH.glob(f"**/*{font_name}*"))
        if candidates:
            font_path = candidates[0]

    # Default ratio for most CJK fonts
    if not font_path:
        logger.debug(f"Font file not found: {font_name}, using default ratio 1.448")
        return 1.448

    try:
        font = TTFont(str(font_path))
        units_per_em = font["head"].unitsPerEm  # type: ignore
        win_ascent = font["OS/2"].usWinAscent  # type: ignore
        win_descent = font["OS/2"].usWinDescent  # type: ignore
        ratio = (win_ascent + win_descent) / units_per_em
        logger.debug(f"Font metrics for {font_name}: ratio={ratio:.3f}")
        return ratio
    except Exception as e:
        logger.warning(f"Failed to read font metrics for {font_name}: {e}")
        return 1.448


def clear_font_cache():
    """Clear font cache"""
    get_builtin_fonts.cache_clear()
    get_font.cache_clear()
    get_ass_to_pil_ratio.cache_clear()
    # 系统字体列表也有 lru_cache: 不清的话本次会话仍返回旧列表，
    # 且因 lru 命中连磁盘缓存都不会重建，刷新语义失效
    get_system_fonts.cache_clear()
    try:
        _FONTS_DISK_CACHE.unlink(missing_ok=True)
    except Exception:
        pass
    logger.debug("Font cache cleared")
