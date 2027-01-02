"""桌面窗口入口。界面用系统自带的 WebView2 显示，通过 js_api 直接调用 Python，不开本地端口。"""

from __future__ import annotations

import argparse
import base64
import ctypes
import hashlib
import json
import logging
import math
import os
import platform
import sys
import tempfile
import threading
import time
import webbrowser
import zlib
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path
from typing import Any

import webview

from . import __version__, agents, export, files, runner
from .core import Core
from .sessions import SessionIndex

APP_NAME = "Claude Subagent Tree"
PREFS: dict[str, tuple[Any, tuple[Any, ...]]] = {  # 设置项：(默认值, 可选值)
    "lang": ("auto", ("auto", "zh", "en")),
    "theme": ("auto", ("auto", "light", "dark")),
    "font": (100, (85, 92, 100, 110, 122, 136)),
    "click": ("panel", ("panel", "app")),
    "brief": (False, (True, False)),
    "sort": ("last", ("last", "created", "title", "subs", "size")),
    "up": (False, (True, False)),
    "group": ("folder", ("folder", "date", "none")),
    "aside": (True, (True, False)),  # 是否显示左侧栏
    "side": (0, (0, *range(180, 801))),  # 左侧栏和右侧面板的宽度，0 为默认
    "panel": (0, (0, *range(240, 4001))),
}
WINDOW, WINDOW_MIN = (1360, 860), (820, 520)  # 默认和最小的窗口大小，按 100% 缩放计
ALERTS = {  # 窗口还没有或无法建立时，用系统对话框显示：(中文, 英文)
    "webview": ("没有找到 Microsoft Edge WebView2 运行库，本程序需要它来显示窗口。\n\n请从微软官方网站下载安装，然后重新打开本程序：\nhttps://developer.microsoft.com/microsoft-edge/webview2/",
                "Microsoft Edge WebView2 Runtime was not found. This app needs it to show its window.\n\nInstall it from Microsoft, then open the app again:\nhttps://developer.microsoft.com/microsoft-edge/webview2/"),
    "running": ("程序已经在运行，但没有找到它的窗口。请稍后再试；仍然不行时，在任务管理器里结束 Claude Subagent Tree 后重新打开。",
                "The app is already running, but its window was not found. Try again shortly. If that does not help, end Claude Subagent Tree in Task Manager and open it again."),
}
log = logging.getLogger("claude_subagent_tree")


def data_dir() -> Path:
    override = os.environ.get("CLAUDE_SUBAGENT_TREE_HOME")
    if override:
        return Path(override).resolve()
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    home = base / "ClaudeSubagentTree"
    old = next((base / n for n in ("AgentTreeViewer", "AgentTalkViewer") if (base / n).is_dir()), None)  # 0.1.1 和 0.1.0 的名字
    if old and not home.exists():
        try:
            old.rename(home)
        except OSError:  # 旧版还开着，或刚关闭、文件还没有放开：这次先用原来的文件夹，下次启动再改名
            return home if home.exists() else old
    return home


def ui_dir() -> Path:
    # PyInstaller 打包后资源在 _MEIPASS 下
    base = Path(getattr(sys, "_MEIPASS", "")) / "claude_subagent_tree" if getattr(sys, "frozen", False) else Path(__file__).parent
    return base / "ui"


def load_prefs(path: Path) -> dict[str, Any]:
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    saved = saved if isinstance(saved, dict) else {}
    return {k: saved[k] if saved.get(k) in choices else default for k, (default, choices) in PREFS.items()}


def system_dark() -> bool:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except (ImportError, OSError):
        return False


def pack(value: Any) -> Any:
    """pywebview 把结果拼成脚本文本传给界面，内容大时很慢。较大的结果先压缩，由界面解开。"""
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8", errors="replace")
    return value if len(raw) < 100_000 else {"packed": base64.b64encode(zlib.compress(raw, 1)).decode()}


class Api:
    """暴露给界面的方法。属性以下划线开头，pywebview 不会把它们暴露出去。"""

    def __init__(self, core: Core, prefs_path: Path) -> None:
        self._core = core
        self._prefs_path = prefs_path
        self._prefs_lock = threading.Lock()
        self._window: Any = None

    @staticmethod
    def _guard(call: Callable[..., Any], *args: Any) -> Any:
        try:
            return pack(call(*args))
        except Exception as exc:  # 界面需要拿到错误说明，而不是一直等待
            log.exception("处理界面请求时出错")
            return {"failed": f"{type(exc).__name__}: {exc}"}

    def about(self) -> dict[str, Any]:
        return {"version": __version__, "claude": str(self._core.index.root), "data": str(data_dir())}

    def prefs(self) -> dict[str, Any]:
        return load_prefs(self._prefs_path)

    def save_prefs(self, values: dict[str, Any]) -> Any:
        def save() -> dict[str, Any]:
            with self._prefs_lock:
                merged = {**load_prefs(self._prefs_path), **{k: v for k, v in values.items() if k in PREFS and v in PREFS[k][1]}}
                runner.write_json(self._prefs_path, merged)
                return merged

        return self._guard(save)

    def set_titlebar(self, dark: bool) -> None:
        """让系统标题栏的深浅色与界面一致。"""
        try:
            hwnd, value = self._window.native.Handle.ToInt32(), ctypes.c_int(1 if dark else 0)
            color = ctypes.c_int(0x1C1C1C if dark else 0xF7F7F7)
            for attr, data in ((20, value), (35, color)):  # 深色标题栏、标题栏底色（后者仅 Windows 11 支持）
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(data), 4)
        except (AttributeError, OSError):
            log.warning("无法设置标题栏颜色", exc_info=True)

    def overview(self, version: str | None = None, viewing: str | None = None) -> Any:
        return self._guard(self._core.overview, version, viewing)

    def timeline(self, disc_id: str) -> Any:
        return self._guard(self._core.timeline, disc_id)

    def job(self, key: str) -> Any:
        return self._guard(self._core.job_detail, key)

    def subagent(self, disc_id: str, use_id: str) -> Any:
        return self._guard(self._core.subagent_reply, disc_id, use_id)

    def subagents(self, disc_id: str) -> Any:
        return self._guard(self._core.subagents, disc_id)

    def agent(self, disc_id: str, agent_id: str, size: str | None = None) -> Any:
        return self._guard(self._core.agent_transcript, disc_id, agent_id, size)

    def agent_step(self, disc_id: str, agent_id: str, use_id: str, full: bool = False) -> Any:
        return self._guard(self._core.agent_step, disc_id, agent_id, use_id, full)

    def rules(self, disc_id: str | None = None) -> Any:
        return self._guard(self._core.rules, disc_id)

    def usage(self, disc_id: str | None = None) -> Any:
        return self._guard(self._core.usage, disc_id)

    def discussion_files(self, disc_id: str) -> Any:
        return self._guard(self._core.discussion_files, disc_id)

    def guess_files(self, key: str) -> Any:
        return self._guard(self._core.guess_files, key)

    def models(self, agent: str) -> Any:
        return self._guard(agents.models, agent)

    def send(self, request: dict[str, Any]) -> Any:
        return self._guard(self._core.send, request, self._prefs_path.parent / "workspace")

    def cancel(self, key: str) -> Any:
        return self._guard(self._core.cancel, key)

    def pick_folder(self, start: str | None = None) -> str | None:
        folder = start if start and os.path.isdir(start) else str(Path.home())
        chosen = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=folder)
        return chosen[0] if chosen else None

    def export(self, request: dict[str, Any]) -> Any:
        """让用户选择保存位置，再把对话或架构图写成文件。取消时返回 cancelled。"""
        def run() -> dict[str, Any]:
            try:
                name, chunks = export.build(self._core, request, ui_dir())
            except export.Missing:
                return {"code": "missing"}
            ext = os.path.splitext(name)[1]
            chosen = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename=name, file_types=("HTML (*.html)" if ext == ".html" else "Markdown (*.md)",))
            if not chosen:
                return {"cancelled": True}
            path = Path(chosen if isinstance(chosen, str) else chosen[0])
            path = path if path.suffix else path.with_name(path.name + ext)
            export.save(path, chunks)
            return {"path": str(path)}

        return self._guard(run)

    def search(self, query: str, within: list[str] | None = None) -> Any:
        return self._guard(self._core.search, query, within)

    def resolve(self, cwd: str | None, candidates: list[str]) -> Any:
        return self._guard(lambda: {c: files.resolve(c, cwd) for c in candidates[:2000]})

    def preview(self, path: str) -> Any:
        return self._guard(files.preview, path)

    def pictures(self, paths: list[str]) -> Any:
        return self._guard(lambda: files.pictures(paths[:2000]))

    def pasted(self, path: str, start: int, index: int) -> Any:
        return self._guard(self._core.pasted, path, start, index)

    def open_path(self, path: str) -> Any:
        return self._guard(files.open_path, path)

    def reveal(self, path: str) -> Any:
        return self._guard(files.reveal, path)

    def open_url(self, url: str) -> bool:
        return url.startswith(("https://", "http://")) and webbrowser.open(url)


def watch(core: Core, stop: threading.Event) -> None:
    """后台定时读取新内容：正在显示的会话每秒查一次，其余每 4～10 秒；有 GPT、Gemini 任务在运行时每 2 秒查一次任务。"""
    try:
        core.refresh(scan=False)  # 先用任务记录和上次的索引显示列表，不等会话扫描
    except Exception:
        log.exception("首次读取任务记录时出错")
    tick, due = 0, 0.0
    while not stop.is_set():
        start = time.monotonic()
        full = start >= due
        try:
            if full or core.follow() or (tick % 2 == 0 and any(j["status"] == "running" for j in core.jobs.values())):
                core.refresh(scan=full)
        except Exception:
            log.exception("刷新记录时出错")
        if full:  # 记录很多时扫描一遍较慢，按用时拉开间隔，后台占用不会随记录增加
            due = start + min(10, max(4, 25 * (time.monotonic() - start)))
        if tick == 0:
            threading.Thread(target=core.warm, daemon=True).start()
        tick += 1
        stop.wait(1)


# ---------------- 启动前的检查 ----------------


def alert(key: str) -> None:
    chinese = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 4
    ctypes.windll.user32.MessageBoxW(None, ALERTS[key][0 if chinese else 1], APP_NAME, 0x10 | 0x10000)  # 错误图标，显示在最前


def _registry(root: str, path: str, name: str) -> Any:
    import winreg

    try:
        with winreg.OpenKey(getattr(winreg, root), path) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def webview2_installed() -> bool:
    """与 pywebview 6.2.1 的 _is_chromium 判断一致。

    不能直接用它的函数：没有 WebView2 时，导入那个模块就会在注册表里写入 IE 兼容设置。
    """
    release = _registry("HKEY_LOCAL_MACHINE", r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full", "Release")
    if not isinstance(release, int) or release < 394802:  # .NET Framework 4.6.2
        return False
    for key in ("{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}", "{2CD8A007-E189-409D-A2C8-9AF4EF3C72AA}",  # 正式版、Beta
                "{0D50BFEC-CD6A-4F9A-964C-C7416E3ACB10}", "{65C35B14-6C1D-4122-AC46-7148CC9D6497}"):  # Dev、Canary
        for root in ("HKEY_CURRENT_USER", "HKEY_LOCAL_MACHINE"):
            wow = "" if root == "HKEY_CURRENT_USER" or platform.machine() == "x86" else "WOW6432Node\\"
            major = str(_registry(root, rf"SOFTWARE\{wow}Microsoft\EdgeUpdate\Clients\{key}", "pv") or "").partition(".")[0]
            if major.isdecimal() and int(major) >= 86:
                return True
    return False


class Instance:
    """同一个数据目录只运行一个程序；用 CLAUDE_SUBAGENT_TREE_HOME 指定了其他目录的互不影响。"""

    def __init__(self, home: Path) -> None:
        folder = os.path.normcase(os.path.realpath(home)).encode("utf-8", "surrogatepass")
        # 沿用 0.1.0 的前缀：旧版还开着时，切到它的窗口，不会两个程序同时用一个文件夹
        self.name = f"AgentTalkViewer-{hashlib.sha256(folder).hexdigest()[:16]}"
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel32.CreateMutexW.restype = ctypes.c_void_p
        self._mutex: int | None = None

    def acquire(self) -> bool:
        ctypes.set_last_error(0)
        mutex = self._kernel32.CreateMutexW(None, False, "Local\\" + self.name)
        error = ctypes.get_last_error()
        if mutex and error != 183:  # 183：已经存在
            self._mutex = mutex
            return True
        if mutex:
            self._kernel32.CloseHandle(ctypes.c_void_p(mutex))
        return error not in (183, 5)  # 5：由管理员权限的实例建立。因其他原因建不了时不妨碍启动

    def release(self) -> None:
        if self._mutex:
            self._kernel32.CloseHandle(ctypes.c_void_p(self._mutex))
            self._mutex = None

    def mark(self, hwnd: int) -> None:
        """在窗口上留下标记，再次启动的程序靠它找到这个窗口。标题相同的可能是别的数据目录，不能用标题找。"""
        ctypes.windll.user32.SetPropW(wintypes.HWND(hwnd), self.name, wintypes.HANDLE(1))

    def find(self) -> int | None:
        found: list[int] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def check(hwnd: int, _: int) -> bool:
            if ctypes.windll.user32.GetPropW(wintypes.HWND(hwnd), self.name):
                found.append(hwnd)
            return not found

        ctypes.windll.user32.EnumWindows(check, 0)
        return found[0] if found else None

    def activate(self) -> bool:
        """把已有窗口切到前台。"""
        hwnd = self.find()
        if hwnd is None:
            return False
        user32 = ctypes.windll.user32
        if user32.IsIconic(wintypes.HWND(hwnd)):
            user32.ShowWindowAsync(wintypes.HWND(hwnd), 9)  # 从最小化还原
        user32.SetForegroundWindow(wintypes.HWND(hwnd))
        return True

    def enter(self, seconds: float = 10) -> bool:
        """可以继续启动时返回 True；已有程序在运行时切到它的窗口，返回 False。"""
        deadline = time.monotonic() + seconds
        while not self.acquire():
            if self.activate():
                return False
            if time.monotonic() > deadline:  # 对方可能正在启动或退出，等过了仍没有窗口才提示
                alert("running")
                return False
            time.sleep(0.2)
        return True


def keep_log(home: Path) -> None:
    """每次启动都新建日志，上一份有内容的留作 app.previous.log。"""
    try:
        if (home / "app.log").stat().st_size:
            os.replace(home / "app.log", home / "app.previous.log")
    except OSError:
        pass


# ---------------- 窗口 ----------------


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


class _Placement(ctypes.Structure):
    _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("show", wintypes.UINT), ("minimized", wintypes.POINT),
                ("maximized", wintypes.POINT), ("normal", wintypes.RECT)]


def work_area() -> tuple[tuple[int, int, int, int], float]:
    """鼠标所在屏幕除去任务栏的范围（实际像素），以及系统缩放比例。"""
    user32 = ctypes.windll.user32
    user32.SetProcessDPIAware()  # pywebview 建窗口前也会设置；先设置好，取到的才是实际像素
    point, info = wintypes.POINT(), _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
    user32.GetCursorPos(ctypes.byref(point))
    user32.MonitorFromPoint.restype = ctypes.c_void_p
    user32.GetMonitorInfoW(ctypes.c_void_p(user32.MonitorFromPoint(point, 1)), ctypes.byref(info))
    return (info.work.left, info.work.top, info.work.right, info.work.bottom), user32.GetDpiForSystem() / 96


def fit_window(saved: dict[str, Any], area: tuple[int, int, int, int], scale: float) -> dict[str, Any]:
    """建窗口用的大小和位置（pywebview 会再乘以缩放比例）：沿用上次的大小，不超出屏幕，居中。"""
    left, top, right, bottom = (v / scale for v in area)
    if not all(isinstance(saved.get(k), int) and saved[k] > 0 for k in ("width", "height")):
        saved = {**saved, "width": WINDOW[0], "height": WINDOW[1]}
    min_width, min_height = min(WINDOW_MIN[0], int(right - left)), min(WINDOW_MIN[1], int(bottom - top))
    width = max(min_width, min(saved["width"], int(right - left)))
    height = max(min_height, min(saved["height"], int(bottom - top)))
    return {"width": width, "height": height, "x": int((left + right - width) / 2), "y": int((top + bottom - height) / 2),
            "min_size": (min_width, min_height), "maximized": saved.get("maximized") is True}


def save_window(hwnd: int, path: Path) -> None:
    """记下窗口大小和是否最大化。最大化或最小化时，记的是还原后的大小。"""
    place = _Placement(length=ctypes.sizeof(_Placement))
    scale = ctypes.windll.user32.GetDpiForWindow(wintypes.HWND(hwnd)) / 96
    if not scale or not ctypes.windll.user32.GetWindowPlacement(wintypes.HWND(hwnd), ctypes.byref(place)):
        return
    # 建窗口时乘以缩放比例后舍去小数，这里向上取整才能还原成原来的数，否则每次打开都会小一点
    width, height = (math.ceil(v / scale - 1e-6) for v in (place.normal.right - place.normal.left, place.normal.bottom - place.normal.top))
    maximized = place.show == 3 or (place.show == 2 and bool(place.flags & 2))
    try:
        runner.write_json(path, {"width": width, "height": height, "maximized": maximized})
    except OSError:
        log.warning("无法保存窗口大小", exc_info=True)


def page_guard() -> Callable[[Any, Any], None]:
    """只允许窗口停在本程序的页面。

    pywebview 会把程序接口注入每一个打开的页面，拖进窗口的网页如果被打开，就能读取文件和发送消息。
    """
    page: list[str] = []

    def check(_: Any, args: Any) -> None:
        url = str(args.Uri).partition("#")[0]
        if not page:
            page.append(url)  # 第一次由 pywebview 打开本程序的页面
        elif url != page[0]:
            args.Cancel = True
            log.warning("已阻止窗口打开其他页面")

    return check


def page_text(home: Path, seconds: float = 40) -> str:
    """在隐藏的窗口里打开界面，返回左侧按钮上的文字；界面没有启动时为空。

    pywebview 注入的脚本与界面脚本共用全局名字，重名时整个界面是空白的，只有真正打开才能发现。
    """
    class Quiet(Api):
        def models(self, agent: str) -> Any:  # 检查时不运行命令行工具
            return {"failed": agent}

    api, found = Quiet(Core(index=SessionIndex(cache=home / "index.json")), home / "prefs.json"), [""]
    window = webview.create_window(APP_NAME, (ui_dir() / "index.html").as_uri(), js_api=api, hidden=True)
    assert window is not None
    api._window = window

    def look() -> None:
        deadline = time.monotonic() + seconds
        while not found[0] and time.monotonic() < deadline:
            time.sleep(0.3)
            if window.events.loaded.is_set():
                found[0] = window.evaluate_js("document.getElementById('usage').innerText") or ""
        window.destroy()

    webview.start(look, gui="edgechromium", private_mode=False, storage_path=str(home / "webview"))
    return found[0]


def self_check(report: Path) -> None:
    """打包后检查用：确认界面文件和窗口组件都能载入，界面能启动。不显示窗口，也不读写数据目录。"""
    import importlib.util

    import webview.platforms.edgechromium  # noqa: F401  会载入 .NET 和 WebView2 的 DLL

    if importlib.util.find_spec("webview.platforms.winforms") is None:
        raise ImportError("缺少 webview.platforms.winforms")
    ui = sorted(p.relative_to(ui_dir()).as_posix() for p in ui_dir().rglob("*") if p.is_file())
    page = None  # 没有 WebView2 时无法检查界面
    if webview2_installed():
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            page = page_text(Path(tmp))
    runner.write_json(report, {"version": __version__, "ui": ui, "page": page})
    quit_now()


def quit_now() -> None:
    """窗口关闭后直接结束进程。

    还没返回的界面调用会把结果送往已销毁的窗口，这时如果解释器正在收尾，pythonnet 会以未处理的异常退出。
    设置和索引都是先写临时文件再替换，中途结束不会损坏；任务在单独的进程里，不受影响。
    """
    logging.shutdown()
    os._exit(0)


def main() -> None:
    parser = argparse.ArgumentParser(prog="claude-subagent-tree", description="查看 Claude Code 的对话、各层子代理和 token 用量")
    parser.add_argument("--debug", action="store_true", help="允许打开开发者工具")
    parser.add_argument("--self-check", type=Path, metavar="FILE", help="检查程序文件是否完整，把结果写入 FILE，不显示窗口")
    args = parser.parse_args()
    if args.self_check:
        self_check(args.self_check)
        return
    if os.name == "nt":  # 让任务栏显示本程序的图标，而不是归到 Python 名下
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Godwolfs.ClaudeSubagentTree")
    if not webview2_installed():
        alert("webview")
        return
    home = data_dir()
    home.mkdir(parents=True, exist_ok=True)
    os.chdir(home)  # Windows 先在当前目录里找程序，不能留在启动时所在的文件夹
    instance = Instance(home)
    if not instance.enter():
        return
    keep_log(home)
    logging.basicConfig(filename=home / "app.log", filemode="w", level=logging.WARNING, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    core = Core(index=SessionIndex(cache=home / "index.json"))
    stop = threading.Event()
    webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False
    webview.settings["ALLOW_FILE_URLS"] = False  # 界面不需要用脚本读取本地文件
    api = Api(core, home / "prefs.json")
    theme = api.prefs()["theme"]
    dark = theme == "dark" or (theme == "auto" and system_dark())
    window = webview.create_window(APP_NAME, (ui_dir() / "index.html").as_uri(), js_api=api, text_select=True,
                                   background_color="#181818" if dark else "#ffffff",
                                   **fit_window(runner.read_json(home / "window.json"), *work_area()))
    assert window is not None
    api._window = window

    def prepare() -> None:  # 窗口已建好、页面还没有打开时执行
        instance.mark(window.native.Handle.ToInt32())
        window.native.webview.NavigationStarting += page_guard()

    window.events.before_show += prepare
    window.events.closing += lambda: save_window(window.native.Handle.ToInt32(), home / "window.json")
    window.events.closed += stop.set
    threading.Thread(target=watch, args=(core, stop), daemon=True).start()
    webview.start(gui="edgechromium", debug=args.debug, icon=str(ui_dir() / "app.ico"), private_mode=False, storage_path=str(home / "webview"))
    instance.release()
    quit_now()
