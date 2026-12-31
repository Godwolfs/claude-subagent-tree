"""构建免安装 zip；机器上装有 Inno Setup 6 或更新版本时再构建安装包。

用法：uv run python packaging/build.py
产物在 dist/ 下。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import check
import notices

ROOT = Path(__file__).resolve().parent.parent
VERSION = re.search(r'__version__ = "([^"]+)"', (ROOT / "src/claude_subagent_tree/__init__.py").read_text(encoding="utf-8")).group(1)

VERSION_INFO = """VSVersionInfo(
  ffi=FixedFileInfo(filevers=({nums}), prodvers=({nums})),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Godwolfs'),
      StringStruct('FileDescription', 'Claude Subagent Tree'),
      StringStruct('FileVersion', '{version}'),
      StringStruct('LegalCopyright', 'MIT License'),
      StringStruct('ProductName', 'Claude Subagent Tree'),
      StringStruct('ProductVersion', '{version}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def version_numbers(version: str) -> str:
    """文件版本信息只接受四个数字，预发行标记（如 -rc.1、rc1）不写进去。"""
    release = re.match(r"\d+(?:\.\d+)*", version)
    if not release:
        raise ValueError(f"版本号格式不对：{version}")
    return ", ".join((release[0].split(".") + ["0"] * 4)[:4])


def find_iscc() -> str | None:
    found = shutil.which("iscc")
    if found:
        return found
    bases = [os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")]
    for base in filter(None, bases):
        for path in sorted(Path(base).glob("Inno Setup */ISCC.exe"), reverse=True):
            return str(path)
    return None


def main() -> int:
    build, dist = ROOT / "build", ROOT / "dist"
    build.mkdir(exist_ok=True)
    (build / "version_info.txt").write_text(VERSION_INFO.format(nums=version_numbers(VERSION), version=VERSION), encoding="utf-8")
    notices.build([])  # 先查一遍已知的依赖，缺许可时不用等打包完才发现
    subprocess.run([sys.executable, "-m", "PyInstaller", "packaging/app.spec", "--noconfirm", "--log-level", "WARN"], cwd=ROOT, check=True)
    for name in ("LICENSE", "README.md", "README.zh-CN.md"):
        shutil.copy2(ROOT / name, dist / "ClaudeSubagentTree" / name)
    bundled = json.loads((build / "bundled.json").read_text(encoding="utf-8"))
    (dist / "ClaudeSubagentTree" / notices.NAME).write_text(notices.build(bundled), encoding="utf-8")
    check.check(dist / "ClaudeSubagentTree")
    archive = shutil.make_archive(str(dist / f"ClaudeSubagentTree-{VERSION}-portable"), "zip", dist, "ClaudeSubagentTree")
    print(f"免安装版：{archive}")
    iscc = find_iscc()
    if not iscc:
        print("没有找到 Inno Setup，跳过安装包")
        return 0
    subprocess.run([iscc, "/Qp", f"/DAppVersion={VERSION}", str(ROOT / "packaging" / "installer.iss")], check=True)
    print(f"安装包：{dist / f'ClaudeSubagentTree-{VERSION}-Setup.exe'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
