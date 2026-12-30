"""videocaptioner package.

Windows 下抑制子进程黑色控制台窗口。

不做全局 subprocess.Popen 替换——asyncio.windows_utils 等标准库在模块级
`class Popen(subprocess.Popen)` 继承它, 替换会直接炸掉导入链。
只定向修补 GUI 运行中真正弹黑框的源头:

1. pydub (转录音频切分/配音合成时调 ffmpeg/ffprobe):
   - pydub/utils.py: `from subprocess import Popen` -> 替换其命名空间的 Popen
   - pydub/audio_segment.py: `import subprocess` -> 替换为注入
     CREATE_NO_WINDOW 的代理对象
2. GPUtil (探测 GPU 型号时执行 nvidia-smi):
   - GPUtil/GPUtil.py: `from subprocess import Popen` -> 替换其命名空间的 Popen
3. 项目内各 subprocess 调用点已显式携带 CREATE_NO_WINDOW
   (faster_whisper.py / video_utils.py 等)。
"""

import os
import subprocess

if os.name == "nt":
    _real_popen = subprocess.Popen

    def _no_window_popen(*args, **kwargs):
        kwargs["creationflags"] = (
            kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
        )
        return _real_popen(*args, **kwargs)

    # 1) pydub (转录音频切分/配音合成时调 ffmpeg、ffprobe):
    #    utils.py 是符号直绑(`from subprocess import Popen`),
    #    audio_segment.py 是属性访问(`import subprocess`), 两种都要补。
    try:
        import pydub.audio_segment as _pd_audio
        import pydub.utils as _pd_utils

        _pd_utils.Popen = _no_window_popen

        class _SubprocessProxy:
            Popen = staticmethod(_no_window_popen)

            def __getattr__(self, name):
                return getattr(subprocess, name)

        _pd_audio.subprocess = _SubprocessProxy()
    except ImportError:
        # pydub 不可用时跳过, 不影响主功能
        pass

# 2) GPUtil (探测 GPU 型号时执行 nvidia-smi):
#    GPUtil.py 里 `from subprocess import Popen` 且未带 CREATE_NO_WINDOW。
#    程序以 GUI 方式运行(无控制台, pythonw 或打包 exe)时, nvidia-smi 的
#    控制台窗口会一闪而过 —— 点"开始转录"即触发(faster_whisper.py 的
#    is_rtx_50_series / is_pascal_gpu 各查询一次)。
#    注意: GPUtil 连带 distutils/setuptools 导入耗时 ~0.23s, 不能在包
#    __init__ 里为打补丁而提前导入 —— 改为延迟打补丁, 首次使用 GPUtil
#    前调用 patch_gputil_popen()(faster_whisper.py / task_factory.py)。
_gputil_patched = False


def patch_gputil_popen() -> None:
    """给 GPUtil 打 CREATE_NO_WINDOW 补丁（幂等，延迟导入 GPUtil）。"""
    global _gputil_patched
    if _gputil_patched or os.name != "nt":
        return
    try:
        import GPUtil.GPUtil as _gputil

        _gputil.Popen = _no_window_popen
    except ImportError:
        pass  # GPUtil 不可用时跳过, 不影响主功能
    finally:
        _gputil_patched = True
