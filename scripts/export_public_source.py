r"""导出开源社区版源码到独立 git 仓库（GPL-3.0 公开仓库用）。

从本地商业版仓库 `git archive HEAD` 导出**已提交**的跟踪文件（内部
文档、营销物料、重置脚本等被 .gitignore 排除的内容天然不会导出），然后：

1. 用 scripts/activation_stub.py 整体替换 videocaptioner/core/activation/
   （商业版激活模块不进公开仓库，其源代码依 GPL-3.0 §6(b) 邮件索取）；
2. 删除 miaowenkuaimu_client_config.json（含验证服务器地址与产品 key）；
3. videocaptioner/config.py：填入开源仓库地址、把 EDITION_NOTICE 换成
   社区版文案；
4. 使用说明.md：把「试用与激活」章节换成社区版说明；
5. 在目标目录 git init + 提交（已存在仓库则增量提交，保留 remote）。

用法：
    python scripts/export_public_source.py                # 默认导出到 ../MiaoWenKuaiMu-public
    python scripts/export_public_source.py --target D:\x  # 指定目标目录
    python scripts/export_public_source.py --push         # 提交后推送到 origin（需代理/网络）

注意：导出的是最近一次 commit 的状态，先在本地仓库提交改动再导出。
"""

import argparse
import io
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STUB_FILE = Path(__file__).with_name("activation_stub.py")
DEFAULT_TARGET = ROOT.parent / "MiaoWenKuaiMu-public"

SOURCE_URL = "https://github.com/k3855008/MiaoWenKuaiMu"

# 社区版 EDITION_NOTICE（与 videocaptioner/config.py 中的商业版文案一一对应）
COMMUNITY_EDITION_NOTICE = (
    "本开源社区版全功能免费、无限制使用，无需激活；"
    "对应源代码即本仓库，完整许可文本见仓库根目录 LICENSE 文件。"
)

COMMUNITY_USAGE_SECTION = (
    "## 试用与激活\n\n"
    "本开源社区版全功能免费、无限制使用，无需激活。\n\n"
    "---\n"
)


def _run(args, cwd, check=True):
    result = subprocess.run(args, cwd=str(cwd), capture_output=True, text=True)
    if check and result.returncode != 0:
        sys.exit(f"[导出失败] {' '.join(args)}\n{result.stdout}\n{result.stderr}")
    return result.stdout


def _git_archive_bytes(cwd) -> bytes:
    result = subprocess.run(["git", "archive", "--format=zip", "HEAD"], cwd=str(cwd), capture_output=True)
    if result.returncode != 0:
        sys.exit(f"[导出失败] git archive\n{result.stdout.decode(errors='replace')}\n{result.stderr.decode(errors='replace')}")
    return result.stdout


def export(target: Path, push: bool) -> None:
    # 1) git archive 导出已提交的跟踪文件（保留目标目录里的 .git）
    target.mkdir(parents=True, exist_ok=True)
    for child in target.iterdir():
        if child.name == ".git":
            continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    archive = _git_archive_bytes(cwd=ROOT)
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        z.extractall(target)

    # 2) 激活模块 → 开源替身
    act_dir = target / "videocaptioner" / "core" / "activation"
    for f in act_dir.iterdir():
        f.unlink()
    shutil.copy(STUB_FILE, act_dir / "__init__.py")

    # 3) 删除客户端验证配置（服务器地址/产品 key/公钥）
    client_cfg = target / "miaowenkuaimu_client_config.json"
    if client_cfg.exists():
        client_cfg.unlink()

    # 4) config.py：仓库地址 + 社区版文案
    cfg_path = target / "videocaptioner" / "config.py"
    text = cfg_path.read_text(encoding="utf-8")
    text, n_url = re.subn(r'MODIFIED_SOURCE_URL = "[^"]*"', f'MODIFIED_SOURCE_URL = "{SOURCE_URL}"', text)
    text, n_notice = re.subn(
        r'EDITION_NOTICE = "[^"]*"',
        f'EDITION_NOTICE = "{COMMUNITY_EDITION_NOTICE}"',
        text,
    )
    cfg_path.write_text(text, encoding="utf-8")

    # 5) 使用说明.md：试用与激活章节 → 社区版说明
    usage_path = target / "使用说明.md"
    if usage_path.exists():
        usage = usage_path.read_text(encoding="utf-8")
        usage, n_usage = re.subn(
            r"## 试用与激活\n[\s\S]*?\n---", COMMUNITY_USAGE_SECTION.rstrip("\n"), usage, count=1
        )
        usage_path.write_text(usage, encoding="utf-8")
    else:
        n_usage = 0

    # 6) git 提交（+可选推送）；首次导出时初始化仓库
    if not (target / ".git").exists():
        _run(["git", "init", "-b", "master"], cwd=target)
    _run(["git", "add", "-A"], cwd=target)
    # git 身份只在主仓库局部配置时，新仓库提交会失败 —— 透传主仓库身份（缺省回退）
    name = _run(["git", "config", "user.name"], cwd=ROOT, check=False).strip() or "MiaoWenKuaiMu"
    email = _run(["git", "config", "user.email"], cwd=ROOT, check=False).strip() or "miaowenkuaimu@users.noreply.github.com"
    commit_result = subprocess.run(
        ["git", "-c", f"user.name={name}", "-c", f"user.email={email}",
         "commit", "-m", "开源社区版：基于 VideoCaptioner（GPL-3.0）的修改版", "-q", "--allow-empty"],
        cwd=str(target), capture_output=True, text=True,
    )
    head = _run(["git", "rev-parse", "--verify", "HEAD"], cwd=target, check=False).strip()
    if not head:
        sys.exit(f"[导出失败] 提交未完成：{commit_result.stderr or commit_result.stdout}")
    if push:
        _run(["git", "push", "-u", "origin", "master"], cwd=target)

    print(f"[导出完成] {target}")
    print(f"  替换激活模块为开源替身、删除客户端验证配置：{client_cfg.name}")
    print(f"  config.py：仓库地址 x{n_url}，社区版权益文案 x{n_notice}")
    print(f"  使用说明.md：试用与激活章节替换 x{n_usage}")
    print(f"  已提交（--push 时已推送 origin master）")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET, help=f"导出目标目录（默认 {DEFAULT_TARGET}）")
    parser.add_argument("--push", action="store_true", help="提交后推送到 origin master")
    args = parser.parse_args()
    export(args.target.resolve(), args.push)


if __name__ == "__main__":
    main()
