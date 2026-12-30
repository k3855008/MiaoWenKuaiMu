import logging
import os
import shutil
import sys
from pathlib import Path

try:
    from videocaptioner._version import __version__ as _raw_version
    # Strip dev suffix (e.g. "1.5.0.dev103+g38544177c" → "1.5.0")
    VERSION = _raw_version.split(".dev")[0]
except Exception:
    VERSION = "0.0.0-dev"
YEAR = 2026

# ------------------------- 品牌信息 -------------------------
# APP_NAME 用于数据目录等文件系统路径，保持 ASCII 以免中文路径兼容问题；
# DISPLAY_NAME 才是界面/窗口上显示的软件名。
APP_NAME = "MiaoWenKuaiMu"
DISPLAY_NAME = "妙文快幕"
AUTHOR = "妙文快幕"
# 品牌改名前的 APP_NAME：用于把老用户的数据目录/工作目录自动迁移过来
PREVIOUS_APP_NAME = "MiaoWenGuan"

# ------------------------- 上游开源信息 -------------------------
# 本软件是「妙文快幕」对开源项目 VideoCaptioner 的修改版本，
# 依 GPL-3.0 分发。以下信息用于合规声明，请勿删除。
UPSTREAM_NAME = "VideoCaptioner"
UPSTREAM_AUTHOR = "Weifeng"
UPSTREAM_URL = "https://github.com/WEIFENG2333/VideoCaptioner"
LICENSE_NAME = "GNU General Public License v3.0 (GPL-3.0)"

# 本修改版源代码仓库 —— GPL-3.0 §6 要求向所有软件接收者提供对应源代码，
# 这里是唯一的链接位（NOTICE.md 与开源声明弹窗都引用它）。
MODIFIED_SOURCE_URL = "https://github.com/k3855008/MiaoWenKuaiMu"

# 依 GPL-3.0 §6 的源代码提供说明（单行常量，export_public_source.py 导出社区版时按版本替换）
EDITION_NOTICE = "本开源社区版全功能免费、无限制使用，无需激活；对应源代码即本仓库，完整许可文本见仓库根目录 LICENSE 文件。"

# GPL-3.0 合规声明（设置页「关于 → 开源声明」弹窗展示，请勿删除）
_UPSTREAM_NOTICE_TAIL = EDITION_NOTICE
if MODIFIED_SOURCE_URL:
    _UPSTREAM_NOTICE_TAIL += f"\n\n本修改版源代码仓库：{MODIFIED_SOURCE_URL}"

UPSTREAM_NOTICE = (
    f"本软件（{DISPLAY_NAME}）基于开源项目 {UPSTREAM_NAME} 修改而来，"
    f"原项目作者 {UPSTREAM_AUTHOR}（{UPSTREAM_URL}），"
    f"遵循 {LICENSE_NAME} 许可分发。\n\n"
    "依据 GPL-3.0，你可以自由使用、修改和再分发本软件，"
    "但必须保留本声明与许可证，并同样以 GPL-3.0 开放源代码。\n\n"
    + _UPSTREAM_NOTICE_TAIL
)

# 帮助/仓库/反馈：上游项目地址（合规声明用）
HELP_URL = UPSTREAM_URL
GITHUB_REPO_URL = UPSTREAM_URL
RELEASE_URL = f"{UPSTREAM_URL}/releases/latest"
FEEDBACK_URL = f"{UPSTREAM_URL}/issues"

# Detect whether running from source tree or pip-installed
_PACKAGE_DIR = Path(__file__).parent
_PROJECT_ROOT = _PACKAGE_DIR.parent

# Frozen (PyInstaller) mode: resources are bundled into the exe temp dir
_IS_FROZEN = getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")

# Development mode: resource/ exists next to the package
_IS_DEV = (_PROJECT_ROOT / "resource").is_dir()

if _IS_FROZEN:
    # Packaged with PyInstaller — read-only resources live in sys._MEIPASS,
    # writable user data (settings, logs, models) goes to platform data dir.
    from platformdirs import user_data_dir

    ROOT_PATH = Path(sys._MEIPASS)
    RESOURCE_PATH = ROOT_PATH / "resource"
    APPDATA_PATH = Path(user_data_dir(APP_NAME))
    WORK_PATH = Path.home() / APP_NAME

    # 品牌改名迁移：老版本的数据目录/工作目录还叫旧名。首次用新名字运行时
    # 把整个目录直接改名过来 —— 一次性、零拷贝，设置/API Key/模型/缓存全保留。
    def _migrate_legacy_dirs() -> None:
        import platformdirs as _pd

        old_appdata = Path(_pd.user_data_dir(PREVIOUS_APP_NAME))
        try:
            if not APPDATA_PATH.exists() and old_appdata.is_dir():
                APPDATA_PATH.parent.mkdir(parents=True, exist_ok=True)
                old_appdata.rename(APPDATA_PATH)
        except OSError:
            pass  # 迁移失败不阻断启动，最坏情况是重新配置
        old_work = Path.home() / PREVIOUS_APP_NAME
        try:
            if not WORK_PATH.exists() and old_work.is_dir():
                old_work.rename(WORK_PATH)
        except OSError:
            pass

    _migrate_legacy_dirs()
elif _IS_DEV:
    ROOT_PATH = _PROJECT_ROOT
    RESOURCE_PATH = ROOT_PATH / "resource"
    APPDATA_PATH = ROOT_PATH / "AppData"
    WORK_PATH = ROOT_PATH / "work-dir"
else:
    # Installed via pip — use platform-appropriate directories
    from platformdirs import user_data_dir

    ROOT_PATH = Path(user_data_dir(APP_NAME))
    RESOURCE_PATH = ROOT_PATH / "resource"
    APPDATA_PATH = ROOT_PATH
    WORK_PATH = Path.home() / APP_NAME

    # 同 frozen 分支：老目录一次性改名迁移
    old_appdata = Path(user_data_dir(PREVIOUS_APP_NAME))
    try:
        if not APPDATA_PATH.exists() and old_appdata.is_dir():
            APPDATA_PATH.parent.mkdir(parents=True, exist_ok=True)
            old_appdata.rename(APPDATA_PATH)
    except OSError:
        pass
    old_work = Path.home() / PREVIOUS_APP_NAME
    try:
        if not WORK_PATH.exists() and old_work.is_dir():
            old_work.rename(WORK_PATH)
    except OSError:
        pass

def _dir_writable(path: Path) -> bool:
    """目录可创建且可写(探针文件写入验证)。

    安装目录可能落在 Program Files 等只读位置, 不可写时模型/程序
    回退到用户数据目录, 避免启动或下载时报权限错。
    """
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_probe"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


if _IS_FROZEN:
    # 模型与转录程序(bin)默认跟随软件安装位置: 用户装到 D:/E: 盘时,
    # 下载内容落在安装目录对应的 models/bin 下, 随软件整体移动/备份。
    # 安装目录不可写(如 Program Files 且普通用户运行)时回退用户数据目录。
    INSTALL_PATH = Path(sys.executable).parent
    _inst_bin = INSTALL_PATH / "bin"
    _inst_models = INSTALL_PATH / "models"
    if _dir_writable(_inst_bin) and _dir_writable(_inst_models):
        BIN_PATH = _inst_bin
        MODEL_PATH = _inst_models
    else:
        BIN_PATH = APPDATA_PATH / "bin"
        MODEL_PATH = APPDATA_PATH / "models"

    # 把只读 _MEIPASS 里捆绑的 ffmpeg 播种到 bin(首启一次), 用户下载的
    # Faster-Whisper-XXL 等程序也落在这里
    _bundled_bin = RESOURCE_PATH / "bin"
    if _bundled_bin.is_dir():
        BIN_PATH.mkdir(parents=True, exist_ok=True)
        for _f in _bundled_bin.iterdir():
            _dst = BIN_PATH / _f.name
            if _dst.exists():
                continue
            try:
                if _f.is_file():
                    shutil.copy2(_f, _dst)
                elif _f.is_dir():
                    # Faster-Whisper-XXL 是完整程序目录(exe + _xxl_data 依赖树)，
                    # 只拷文件会把它整个跳过 → frozen 版本地转录永远找不到程序
                    shutil.copytree(_f, _dst)
            except OSError:
                pass
else:
    BIN_PATH = RESOURCE_PATH / "bin"
    MODEL_PATH = APPDATA_PATH / "models"
ASSETS_PATH = RESOURCE_PATH / "assets"
SUBTITLE_STYLE_PATH = RESOURCE_PATH / "subtitle_style"
TRANSLATIONS_PATH = RESOURCE_PATH / "translations"
FONTS_PATH = RESOURCE_PATH / "fonts"

# Fallback: bundled fonts inside the package (for pip install)
_BUNDLED_FONTS = _PACKAGE_DIR / "resources" / "fonts"
if not FONTS_PATH.exists() and _BUNDLED_FONTS.exists():
    FONTS_PATH = _BUNDLED_FONTS

LOG_PATH = APPDATA_PATH / "logs"
LLM_LOG_FILE = LOG_PATH / "llm_requests.jsonl"
SETTINGS_PATH = APPDATA_PATH / "settings.json"
CACHE_PATH = APPDATA_PATH / "cache"

FASTER_WHISPER_PATH = BIN_PATH / "Faster-Whisper-XXL"

# Logging
LOG_LEVEL = logging.INFO
LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"

# Add bin paths to PATH (only if they exist)
if BIN_PATH.exists():
    os.environ["PATH"] = str(FASTER_WHISPER_PATH) + os.pathsep + os.environ["PATH"]
    os.environ["PATH"] = str(BIN_PATH) + os.pathsep + os.environ["PATH"]

if (BIN_PATH / "vlc").exists():
    os.environ["PYTHON_VLC_MODULE_PATH"] = str(BIN_PATH / "vlc")

# Create data directories
for p in [CACHE_PATH, LOG_PATH, WORK_PATH, MODEL_PATH]:
    p.mkdir(parents=True, exist_ok=True)
