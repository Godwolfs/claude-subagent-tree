"""文件相关操作：识别文字里提到的路径、打开文件、在资源管理器中定位、预览、按时间推断产出文件。

对话内容来自模型，不可信，所以打开前有两条限制：
- 不访问网络路径（\\\\server\\share），避免仅仅查看记录就向外部主机发起连接；
- 只有文档、图片、数据类文件交给系统默认程序；脚本和代码用编辑器打开；程序类文件不打开，只能定位。
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import stat
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import unquote

# 交给系统默认程序打开也不会执行代码的类型
SAFE_OPEN = {".md", ".markdown", ".txt", ".log", ".pdf", ".docx", ".xlsx", ".pptx", ".rtf", ".odt",
             ".csv", ".tsv", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".tif", ".tiff", ".mp4", ".mp3",
             ".wav", ".webm", ".mov", ".html", ".htm", ".zip", ".7z", ".epub"}
# 不论内容如何都不打开的类型
BLOCKED = {".exe", ".com", ".scr", ".pif", ".msi", ".msix", ".appx", ".lnk", ".url", ".hta", ".cpl", ".dll", ".sys", ".jar",
           ".reg", ".chm", ".application", ".gadget", ".msc", ".iso", ".vhd", ".vhdx", ".scf",
           # 可以带宏的 Office 文件，旧格式从扩展名看不出有没有宏
           ".doc", ".xls", ".ppt", ".docm", ".xlsm", ".pptm"}
IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
          ".bmp": "image/bmp", ".ico": "image/x-icon"}
PICTURES = {*IMAGES, ".svg"}  # 可以直接显示在对话里的图片
SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache",
             ".next", ".cache"}
PREVIEW_LIMIT = 1_000_000
IMAGE_LIMIT = 25_000_000

_LINE_SUFFIX = re.compile(r"(?:#L\d+(?:-L?\d+)?|:\d+(?:[:-]\d+)?)$")
_IN_TEXT = re.compile(r"`([^`\n]{2,300})`|\]\(<?([^)>\n]{2,400})>?\)|((?<![A-Za-z])[A-Za-z]:[\\/][^\s\"'`<>|*?，。；：、（）()\[\]]{2,300})")

_SPLIT = re.compile(r"[\s\"'`<>|*?;,，。；：、（）()\[\]{}=]+")
_QUOTED = re.compile(r"\"([^\"\n]{3,400})\"|'([^'\n]{3,400})'|`([^`\n]{3,400})`")
_FILE_TOKEN = re.compile(r"[^\n]{1,390}\.[A-Za-z0-9]{1,8}")
_FILE_TYPES = set("""md markdown txt log rst tex pdf doc docx xls xlsx ppt pptx csv tsv json jsonl yaml yml toml ini cfg conf env xml html htm css
scss less js mjs cjs jsx ts tsx vue svelte py pyi ipynb java kt go rs c h cc cpp hpp cs php rb swift lua r m sql sh bash ps1 psm1 bat cmd
png jpg jpeg gif svg webp bmp ico mp3 mp4 wav zip gz tar 7z db sqlite lock patch diff tmpl tpl jinja j2 npy npz pt pkl parquet""".split())
_CD = re.compile(r"\bcd\s+(\"[^\"]+\"|'[^']+'|[^\s;&|]+)")
_TASK_OUTPUT = re.compile(r"[\\/]tasks[\\/][^\\/]+\.output$")  # Claude Code 自己保存的后台命令输出


def is_network(path: str) -> bool:
    return path.replace("/", "\\").startswith(("\\\\", "\\??\\"))  # 后一种是系统内部写法，也能指向网络


def resolve(candidate: str, cwd: str | None) -> str | None:
    """把文字里的路径写法变成真实存在的绝对路径；不是路径或不存在则返回 None。"""
    text = candidate.strip().strip("\"'<>")
    if text.lower().startswith("file:///"):
        text = unquote(text[8:])
    if not 1 < len(text) <= 400 or is_network(text) or any(c in text for c in "\n\r\0*?|<>\"") or "://" in text:
        return None
    for value in dict.fromkeys((text, unquote(text), _LINE_SUFFIX.sub("", text), _LINE_SUFFIX.sub("", unquote(text)))):
        value = value.rstrip(".,;，。；")
        if is_network(value) or not value:
            continue
        if not re.match(r"^[A-Za-z]:[\\/]", value):
            # 相对路径至少要像个文件或目录，避免把普通单词当成路径
            if not cwd or is_network(cwd) or not re.search(r"[\\/.]", value) or value.startswith(("/", "\\")) or ":" in value:
                continue
            value = os.path.join(cwd, value)
        value = os.path.normpath(value)
        try:
            if os.path.exists(value):
                return value
        except (OSError, ValueError):
            continue
    return None


def mentioned(text: str, cwd: str | None) -> list[str]:
    """文字里提到且真实存在的文件（不含目录）。"""
    out: dict[str, str] = {}
    for match in _IN_TEXT.finditer(text):
        path = resolve(next(g for g in match.groups() if g), cwd)
        if path and os.path.isfile(path):
            out.setdefault(os.path.normcase(path), path)
    return list(out.values())


def written_by(command: str, cwd: str | None, start: float, end: float, seen: dict[str, tuple[float, float] | None]) -> list[str]:
    """命令里写到、并且在命令执行期间新建或修改过的文件。之后又被改过的文件只能靠创建时间认出来。

    seen 记着查过的路径，同一份记录里的命令共用，避免反复访问磁盘。
    """
    bases = [cwd or ""] + [os.path.join(cwd or "", _drive(m.strip("\"'"))) for m in _CD.findall(command)]
    out: dict[str, str] = {}
    quoted = ("".join(m.groups("")) for m in _QUOTED.finditer(command))  # 路径里有空格时，引号里的整段才是路径
    for token in dict.fromkeys([*_SPLIT.split(command), *quoted]):
        token = _drive(token.rstrip(".:"))
        if len(token) > 400 or "://" in token or not _FILE_TOKEN.fullmatch(token):
            continue
        # json.loads 这类写法也带点；不含斜杠时，扩展名是常见文件类型才去查磁盘
        if "/" not in token and "\\" not in token and token.rpartition(".")[2].lower() not in _FILE_TYPES:
            continue
        for base in [""] if re.match(r"[A-Za-z]:[\\/]", token) else bases:
            path = os.path.normpath(os.path.join(base, token))
            if not os.path.isabs(path) or is_network(path):
                continue
            if path not in seen:
                seen[path] = _file_times(path)
            if any(start - 1 <= t <= end + 2 for t in seen[path] or ()) and not _TASK_OUTPUT.search(path):
                out.setdefault(os.path.normcase(path), path)
                break
    return list(out.values())


def _file_times(path: str) -> tuple[float, float] | None:
    """文件的修改时间和创建时间；不存在或不是文件时返回 None。"""
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return (st.st_mtime, getattr(st, "st_birthtime", st.st_mtime)) if stat.S_ISREG(st.st_mode) else None


def _drive(path: str) -> str:
    """Git Bash 的 /c/dir 写法换成 C:/dir。"""
    return re.sub(r"^/([A-Za-z])/", r"\1:/", path) if path.startswith("/") else path


def describe(path: str) -> dict[str, Any]:
    info: dict[str, Any] = {"path": path, "name": os.path.basename(path) or path, "exists": False, "is_dir": False, "size": None, "mtime": None}
    if is_network(path):
        return info
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return info
    info.update(exists=True, is_dir=stat.S_ISDIR(st.st_mode), size=st.st_size, mtime=st.st_mtime)
    return info


def _editor() -> str:
    code = shutil.which("code")
    candidates = [Path(code).parent.parent / "Code.exe"] if code else []
    candidates.append(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "Code.exe")
    # 直接用 Code.exe：经由 code.cmd 时，文件名里的特殊字符会被命令解释器处理
    return next((str(c) for c in candidates if c.is_file()), "notepad.exe")


def looks_binary(path: str) -> bool:
    with open(path, "rb") as fh:
        head = fh.read(8192)
    return b"\0" in head and not head.startswith((b"\xff\xfe", b"\xfe\xff"))


def _explore(folder: str) -> None:
    # explorer 把逗号当作参数分隔符，所以路径总要带引号；列表形式的参数只在有空格时才加
    folder = os.path.normpath(folder)
    subprocess.Popen(f"explorer.exe {folder}" if folder.endswith("\\") else f'explorer.exe "{folder}"')


def open_path(path: str) -> dict[str, Any]:
    if is_network(path):
        return {"ok": False, "code": "network"}
    if not os.path.isabs(path) or not os.path.exists(path):
        return {"ok": False, "code": "missing"}
    if os.path.isdir(path):
        _explore(path)
        return {"ok": True}
    # Windows 会忽略文件名末尾的点和空格，先去掉再判断类型；含冒号的是 NTFS 附加流，不打开
    name = os.path.basename(path).rstrip(". ").lower()
    ext = os.path.splitext(name)[1]
    if ext in BLOCKED or ":" in name:
        return {"ok": False, "code": "blocked"}
    try:
        if ext in SAFE_OPEN:
            os.startfile(os.path.normpath(path))
        elif looks_binary(path):
            return {"ok": False, "code": "binary"}
        else:
            subprocess.Popen([_editor(), os.path.normpath(path)])
    except OSError:
        return {"ok": False, "code": "failed"}
    return {"ok": True}


def reveal(path: str) -> dict[str, Any]:
    """在资源管理器中选中文件；文件已不在时打开最近的上级目录。"""
    if is_network(path):
        return {"ok": False, "code": "network"}
    if not os.path.isabs(path) or '"' in path:
        return {"ok": False, "code": "missing"}
    path = os.path.normpath(path)
    if os.path.exists(path):
        # explorer 要求 /select, 与带引号的路径连写，列表形式的参数会被加错引号
        subprocess.Popen(f'explorer.exe /select,"{path}"')
        return {"ok": True}
    parent = os.path.dirname(path)
    while parent and not os.path.isdir(parent):
        upper = os.path.dirname(parent)
        if upper == parent:
            return {"ok": False, "code": "missing"}
        parent = upper
    _explore(parent)
    return {"ok": True, "code": "parent", "path": parent}


def decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError as exc:
            # 截断处可能正好切在一个字符中间，这不算编码错误
            if exc.start >= len(data) - 4:
                return data[: exc.start].decode(encoding)
    return data.decode("utf-8", "replace")


def pictures(paths: list[str]) -> dict[str, int]:
    """其中能直接显示在对话里的图片，以及它们的修改时间；界面用修改时间判断图片有没有换过。"""
    out = {}
    for path in paths:
        if is_network(path) or not os.path.isabs(path) or os.path.splitext(path)[1].lower() not in PICTURES:
            continue
        try:
            info = os.stat(path)
        except (OSError, ValueError):
            continue
        if stat.S_ISREG(info.st_mode) and 0 < info.st_size <= IMAGE_LIMIT:
            out[path] = info.st_mtime_ns // 1_000_000
    return out


def preview(path: str) -> dict[str, Any]:
    info = describe(path)
    if not info["exists"]:
        return {**info, "kind": "missing"}
    try:
        if info["is_dir"]:
            entries = sorted(os.scandir(path), key=lambda e: (not e.is_dir(), e.name.lower()))[:500]
            return {**info, "kind": "dir", "entries": [{"path": e.path, "name": e.name, "is_dir": e.is_dir()} for e in entries]}
        ext = os.path.splitext(path)[1].lower()
        if ext in IMAGES:
            if info["size"] > IMAGE_LIMIT:
                return {**info, "kind": "binary"}
            data = base64.b64encode(Path(path).read_bytes()).decode()
            return {**info, "kind": "image", "data": f"data:{IMAGES[ext]};base64,{data}"}
        if looks_binary(path):
            return {**info, "kind": "binary"}
        with open(path, "rb") as fh:
            text = decode(fh.read(PREVIEW_LIMIT))
        return {**info, "kind": "markdown" if ext in (".md", ".markdown") else "text", "text": text,
                "truncated": info["size"] > PREVIEW_LIMIT}
    except OSError as exc:
        return {**info, "kind": "error", "text": str(exc)}


def changed_between(cwd: str | None, start: float, end: float, seconds: float = 6.0) -> dict[str, Any]:
    """工作目录里在 [start, end] 期间新建或修改、之后没再改过的文件。只是按时间推断，不代表一定由该任务写入。"""
    out: list[dict[str, Any]] = []
    if not cwd or is_network(cwd) or not os.path.isdir(cwd):
        return {"files": out, "partial": False, "searched": False}
    root = os.path.normpath(cwd)
    if os.path.normcase(root) == os.path.normcase(str(Path.home())) or os.path.dirname(root) == root:
        return {"files": out, "partial": False, "searched": False}  # 用户目录和盘符根目录太大，也没有参考价值
    deadline = time.monotonic() + seconds
    stack = [root]
    while stack:
        if time.monotonic() > deadline or len(out) >= 500:
            return {"files": out, "partial": True, "searched": True}
        try:
            entries = list(os.scandir(stack.pop()))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    if entry.name not in SKIP_DIRS and not entry.is_junction():
                        stack.append(entry.path)
                    continue
                mtime = entry.stat(follow_symlinks=False).st_mtime
            except OSError:
                continue
            if start - 1 <= mtime <= end + 3:
                out.append({"path": entry.path, "kind": "changed"})
    out.sort(key=lambda f: f["path"].lower())
    return {"files": out, "partial": False, "searched": True}
