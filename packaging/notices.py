"""汇总打包内容的第三方许可，缺少任何一个都会报错。不联网。

许可文本的来源：
- Python 依赖：已安装内容里自带的许可文件；没有带的，放在 packaging/licenses/<名称>.txt；
- Python 本身：安装目录里的 LICENSE.txt；
- 随 Python 和 pywebview 一起分发的其他组件：packaging/licenses/<名称>.txt。
"""

from __future__ import annotations

import os
import re
import sys
import sysconfig
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement

NAME = "THIRD-PARTY-NOTICES.txt"
LICENSES = Path(__file__).resolve().parent / "licenses"
APP = "claude-subagent-tree"
# 不是 Python 包、但会打包进去的组件，以及许可文本从哪里取
COMPONENTS = {
    "Microsoft.Web.WebView2": "NuGet 包 Microsoft.Web.WebView2 里的 LICENSE.txt",
    "OpenSSL": "OpenSSL 源码里的 LICENSE.txt",
    "libffi": "libffi 源码里的 LICENSE",
    "expat": "expat 源码里的 COPYING",
    "zlib": "zlib 源码里的 LICENSE",
    "zstd": "zstd 源码里的 LICENSE",
    "mpdecimal": "CPython 源码 Doc/license.rst 的 libmpdec 一节",
}
_LICENSE_FILE = re.compile(r"^(licen[cs]e|copying|notice|authors)", re.IGNORECASE)


class MissingLicense(Exception):
    """有组件找不到许可文本。"""


def _key(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def runtime_distributions(root: str = APP) -> set[str]:
    """运行时依赖，含间接依赖，不含 root 自己。"""
    found: set[str] = set()
    todo = [root]
    while todo:
        for line in metadata.requires(todo.pop()) or []:
            requirement = Requirement(line)
            if requirement.marker and not requirement.marker.evaluate({"extra": ""}):
                continue
            if (name := _key(requirement.name)) not in found:
                found.add(name)
                todo.append(name)
    return found


def bundled_distributions(sources: list[str]) -> set[str]:
    """打包进去的文件分别属于哪些 Python 包。"""
    site = os.path.normcase(sysconfig.get_paths()["purelib"]) + os.sep
    inside = [p for p in (os.path.normcase(os.path.normpath(s)) for s in sources) if p.startswith(site)]
    if not inside:
        return set()
    owner = {os.path.normcase(os.path.normpath(str(dist.locate_file(f)))): _key(dist.metadata["Name"])
             for dist in metadata.distributions() for f in dist.files or []}
    unknown = [p for p in inside if p not in owner]
    if unknown:
        raise MissingLicense("不知道这些文件属于哪个包，无法确认许可：" + "、".join(unknown[:5]))
    return {owner[p] for p in inside}


def distribution_texts(name: str) -> list[str]:
    """包里自带的许可文件，包括它内含的其他包的。"""
    dist = metadata.distribution(name)
    paths = [Path(str(dist.locate_file(f))) for f in dist.files or [] if _LICENSE_FILE.match(f.name) and f.suffix.lower() not in {".py", ".pyc"}]
    return [text for p in sorted(paths) if p.is_file() and (text := p.read_text(encoding="utf-8", errors="replace").strip())]


def _manual(name: str, folder: Path) -> list[str]:
    path = folder / f"{name}.txt"
    text = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
    return [text] if text else []


def build(sources: list[str], *, folder: Path = LICENSES, python: Path | None = None) -> str:
    """生成许可汇总。sources 是打包进去的文件的来源路径。"""
    sections: list[tuple[str, list[str]]] = []
    missing: list[str] = []
    python = python or Path(sys.base_prefix) / "LICENSE.txt"
    text = python.read_text(encoding="utf-8", errors="replace").strip() if python.is_file() else ""
    sections.append((f"Python {sys.version.split()[0]}", [text]))
    if not text:
        missing.append(f"Python：{python} 不存在或为空")
    # pyinstaller 的启动程序会成为 exe 的一部分
    for name in sorted((runtime_distributions() | bundled_distributions(sources) | {"pyinstaller"}) - {APP}):
        dist = metadata.distribution(name)
        texts = distribution_texts(name) or _manual(name, folder)
        sections.append((f"{dist.metadata['Name']} {dist.version}", texts))
        if not texts:
            home = dist.metadata["Home-page"] or "它的项目主页"
            missing.append(f"{name}：安装内容里没有许可文件，请从 {home} 取得原文，存为 {folder / (name + '.txt')}")
    for name, origin in COMPONENTS.items():
        texts = _manual(name, folder)
        sections.append((name, texts))
        if not texts:
            missing.append(f"{name}：请取{origin}，存为 {folder / (name + '.txt')}")
    if missing:
        raise MissingLicense("缺少第三方许可：\n  " + "\n  ".join(missing))
    line = "=" * 78
    head = "Claude Subagent Tree includes the third-party software listed below. Each part is covered by its own license.\n"
    return head + "".join(f"\n{line}\n{title}\n{line}\n\n" + "\n\n".join(texts) + "\n" for title, texts in sections)


if __name__ == "__main__":
    try:
        build([])
    except MissingLicense as exc:
        sys.exit(str(exc))
    print("许可齐全")
