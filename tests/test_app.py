"""启动检查、窗口大小、单实例和设置保存。不建立可见的窗口，也不弹出对话框。"""

import ctypes
import json
import os
import subprocess
import sys
import threading
from ctypes import wintypes
from types import SimpleNamespace

import pytest

from claude_subagent_tree import main as app
from claude_subagent_tree import runner


@pytest.fixture(autouse=True)
def alerts(monkeypatch):
    shown = []
    monkeypatch.setattr(app, "alert", shown.append)
    return shown


@pytest.fixture
def hidden_window():
    """一个从不显示的系统窗口。没有边框，系统不会按屏幕大小限制它。"""
    user32 = ctypes.windll.user32
    user32.CreateWindowExW.restype = ctypes.c_void_p
    hwnd = user32.CreateWindowExW(0, "STATIC", "test", 0x80000000, 10, 10, 1000, 700, None, None, None, None)
    assert hwnd
    yield hwnd
    user32.DestroyWindow(wintypes.HWND(hwnd))


# ---------------- 设置 ----------------


@pytest.mark.parametrize("step", ["write_text", "replace"])
def test_interrupted_save_keeps_old_prefs(tmp_path, monkeypatch, step):
    path = tmp_path / "prefs.json"
    api = app.Api(SimpleNamespace(), path)
    assert api.save_prefs({"theme": "dark", "font": 122})["theme"] == "dark"

    def half(self, text, **kwargs):
        with open(self, "w", encoding="utf-8") as fh:
            fh.write(text[: len(text) // 2])
        raise OSError(28, "磁盘已满")

    def broken(*_):
        raise OSError(28, "磁盘已满")

    monkeypatch.setattr(*((app.Path, "write_text", half) if step == "write_text" else (runner.os, "replace", broken)))
    assert "failed" in api.save_prefs({"theme": "light"})
    assert (api.prefs()["theme"], api.prefs()["font"]) == ("dark", 122)


def test_save_waits_for_a_reader(tmp_path):
    path = tmp_path / "prefs.json"
    runner.write_json(path, {"a": 1})
    with path.open(encoding="utf-8"):  # Windows 不允许替换正被打开的文件
        thread = threading.Thread(target=runner.write_json, args=(path, {"a": 2}))
        thread.start()
        thread.join(0.2)
        assert thread.is_alive()
    thread.join(5)
    assert runner.read_json(path) == {"a": 2}


def test_previous_log_is_kept(tmp_path):
    current, previous = tmp_path / "app.log", tmp_path / "app.previous.log"
    app.keep_log(tmp_path)
    assert not previous.exists()
    current.write_text("出错", encoding="utf-8")
    app.keep_log(tmp_path)
    assert previous.read_text(encoding="utf-8") == "出错" and not current.exists()
    current.write_text("", encoding="utf-8")
    app.keep_log(tmp_path)  # 空日志不覆盖有内容的
    assert previous.read_text(encoding="utf-8") == "出错"


# ---------------- 窗口 ----------------


@pytest.mark.parametrize("area,scale", [((0, 0, 1366, 728), 1), ((0, 0, 1920, 1032), 1.5), ((0, 0, 3840, 2076), 1.75), ((0, 40, 1280, 720), 1),
                                        ((-1920, 100, 0, 1140), 1.25), ((0, 0, 1366, 720), 1.5), ((0, 0, 7680, 4280), 1)])
@pytest.mark.parametrize("saved", [{}, {"width": 5000, "height": 4000}, {"width": 1, "height": 1}, {"width": 900, "height": 600, "maximized": True},
                                   {"width": "a", "height": 600}, {"width": float("nan"), "height": 600}, {"height": -5, "width": 900}])
def test_window_fits_the_screen(area, scale, saved):
    win = app.fit_window(saved, area, scale)
    # pywebview 建窗口时的换算
    left, top, width, height = (int(win[k] * scale) for k in ("x", "y", "width", "height"))
    assert left >= area[0] - 1 and top >= area[1] - 1 and left + width <= area[2] + 1 and top + height <= area[3] + 1
    assert abs((left - area[0]) - (area[2] - left - width)) <= 4 and abs((top - area[1]) - (area[3] - top - height)) <= 4
    assert win["min_size"][0] <= win["width"] and win["min_size"][1] <= win["height"]
    assert win["maximized"] is (saved.get("maximized") is True)


def test_default_and_saved_sizes_are_used_when_they_fit():
    area = (0, 0, 3840, 2076)
    assert (app.fit_window({}, area, 1.75)["width"], app.fit_window({}, area, 1.75)["height"]) == app.WINDOW
    assert app.fit_window({"width": 1000, "height": 700}, area, 1.75)["width"] == 1000


def test_window_size_round_trip(hidden_window, tmp_path, monkeypatch):
    """存下再打开，大小不会一次次变小。"""
    user32, path = ctypes.windll.user32, tmp_path / "window.json"
    for scale in (1, 1.25, 1.5, 1.75, 2.25):
        monkeypatch.setattr(user32, "GetDpiForWindow", lambda _, s=scale: int(96 * s))
        for width, height in ((1360, 860), (821, 523), (1003, 777)):
            user32.SetWindowPos(wintypes.HWND(hidden_window), None, 0, 0, int(width * scale), int(height * scale), 0x0016)  # 不移动、不激活
            app.save_window(hidden_window, path)
            assert runner.read_json(path) == {"width": width, "height": height, "maximized": False}


def test_work_area_is_sane():
    (left, top, right, bottom), scale = app.work_area()
    assert right - left > 300 and bottom - top > 200 and 1 <= scale <= 5


def test_page_guard():
    check = app.page_guard()

    def go(url):
        args = SimpleNamespace(Uri=url, Cancel=False)
        check(None, args)
        return args.Cancel

    home = "file:///C:/app/ui/index.html"
    assert not go(home) and not go(home) and not go(home + "#a")
    assert all(go(u) for u in ("file:///C:/Users/x/a.html", "https://example.com/", "about:blank", "data:text/html,x", home + "?x"))


# ---------------- 单实例 ----------------


def test_one_instance_per_data_folder(tmp_path):
    first, again, other = app.Instance(tmp_path), app.Instance(tmp_path / "x" / ".."), app.Instance(tmp_path / "other")
    assert first.name == again.name != other.name
    try:
        assert first.acquire() and not again.acquire() and other.acquire()
        code = "import sys; from pathlib import Path; from claude_subagent_tree.main import Instance; sys.exit(Instance(Path(sys.argv[1])).acquire())"
        assert subprocess.run([sys.executable, "-c", code, str(tmp_path)], check=False).returncode == 0  # 另一个进程也拿不到
        first.release()
        assert again.acquire()
    finally:
        for item in (first, again, other):
            item.release()


def test_second_start_switches_to_the_window(tmp_path, hidden_window, monkeypatch, alerts):
    first, second, other = app.Instance(tmp_path), app.Instance(tmp_path), app.Instance(tmp_path / "other")
    calls = []
    monkeypatch.setattr(ctypes.windll.user32, "SetForegroundWindow", lambda h: calls.append(h.value))
    try:
        assert first.enter()
        assert second.enter(seconds=0.3) is False and alerts == ["running"]  # 对方还没有窗口
        first.mark(hidden_window)
        assert second.enter() is False and calls == [hidden_window] and alerts == ["running"]
        assert other.find() is None
        first.release()  # 对方已在退出：接着启动
        assert second.enter()
    finally:
        first.release()
        second.release()


# ---------------- WebView2 ----------------


NET = ("HKEY_LOCAL_MACHINE", r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full")
RUNTIME = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
MACHINE = ("HKEY_LOCAL_MACHINE", rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{RUNTIME}")
USER = ("HKEY_CURRENT_USER", rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{RUNTIME}")


@pytest.mark.parametrize("found,expected", [
    ({NET: 528040, MACHINE: "120.0.1.2"}, True), ({NET: 528040, USER: "86.0.622.0"}, True), ({NET: 528040}, False),
    ({NET: 528040, MACHINE: "0.0.0.0"}, False), ({NET: 528040, MACHINE: ""}, False), ({NET: 528040, MACHINE: "85.9"}, False),
    ({NET: 1000, MACHINE: "120.0"}, False), ({MACHINE: "120.0"}, False)])
def test_webview2_check(monkeypatch, found, expected):
    monkeypatch.setattr(app.platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(app, "_registry", lambda root, path, name: found.get((root, path)))
    assert app.webview2_installed() is expected


@pytest.fixture
def started(home, monkeypatch):
    """运行 main()，用替身代替真实窗口，返回建窗口时的参数。"""
    monkeypatch.setenv("CLAUDE_SUBAGENT_TREE_HOME", str(home / "data"))
    monkeypatch.setattr(sys, "argv", ["claude-subagent-tree"])
    monkeypatch.setattr(app, "watch", lambda *_: None)
    calls = {}

    class Hook(list):
        def __iadd__(self, item):
            self.append(item)
            return self

    def create(*args, **kwargs):
        calls["window"] = kwargs
        return SimpleNamespace(events=SimpleNamespace(before_show=Hook(), closing=Hook(), closed=Hook()))

    monkeypatch.setattr(app.webview, "create_window", create)
    monkeypatch.setattr(app.webview, "start", lambda **kwargs: calls.update(start=kwargs))
    monkeypatch.setattr(app, "quit_now", lambda: calls.update(quit=True))
    return calls


def test_main_without_webview2(started, home, monkeypatch, alerts):
    monkeypatch.setattr(app, "webview2_installed", lambda: False)
    app.main()
    assert alerts == ["webview"] and started == {} and not (home / "data").exists()


def test_main_opens_with_saved_size(started, home, monkeypatch, alerts):
    monkeypatch.setattr(app, "webview2_installed", lambda: True)
    monkeypatch.setattr(app, "work_area", lambda: ((0, 0, 1920, 1040), 1.0))
    (home / "data").mkdir()
    (home / "data" / "window.json").write_text(json.dumps({"width": 1000, "height": 700, "maximized": True}), encoding="utf-8")
    app.main()
    assert started["start"]["gui"] == "edgechromium" and alerts == []
    assert {k: started["window"][k] for k in ("width", "height", "maximized")} == {"width": 1000, "height": 700, "maximized": True}
    running = app.Instance(home / "data")
    assert running.acquire()  # main 结束后已经让出
    started.clear()
    monkeypatch.setattr(app.Instance, "activate", lambda self: True)
    app.main()  # 已有一个在运行：不再建窗口
    assert started == {}
    running.release()


@pytest.mark.parametrize("name", ["AgentTalkViewer", "AgentTreeViewer"])
def test_data_folder_from_the_old_name(tmp_path, monkeypatch, name):
    """0.1.0 叫 Agent Talk Viewer，0.1.1 叫 Agent Tree Viewer：它们的数据文件夹改成新名字；旧版还开着时先沿用，关掉后再改。"""
    monkeypatch.delenv("CLAUDE_SUBAGENT_TREE_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    old, new = tmp_path / name, tmp_path / "ClaudeSubagentTree"
    assert app.data_dir() == new and not new.exists()
    old.mkdir()
    with (old / "app.log").open("w"):  # 旧版运行时一直开着日志
        assert app.data_dir() == old and not new.exists()
    assert app.data_dir() == new and (new / "app.log").exists() and not old.exists()
    old.mkdir()
    assert app.data_dir() == new and old.exists()  # 新文件夹已经有了，不再动旧的


def test_dialog_follows_system_language(monkeypatch):
    monkeypatch.undo()  # 取回真正的 alert
    shown = []
    monkeypatch.setattr(ctypes.windll.user32, "MessageBoxW", lambda *args: shown.append(args[1]))
    for language in (0x0804, 0x0404, 0x0409, 0x0411):
        monkeypatch.setattr(ctypes.windll.kernel32, "GetUserDefaultUILanguage", lambda value=language: value)
        app.alert("webview")
    assert [("运行库" in s) for s in shown] == [True, True, False, False]
    assert all("https://developer.microsoft.com/microsoft-edge/webview2/" in s for s in shown)


def test_self_check_reports_ui_files(tmp_path):
    report = tmp_path / "report.json"
    env = {**os.environ, "CLAUDE_SUBAGENT_TREE_HOME": str(tmp_path / "data")}
    subprocess.run([sys.executable, "-m", "claude_subagent_tree", "--self-check", str(report)], env=env, check=True, timeout=60)
    data = runner.read_json(report)
    assert "index.html" in data["ui"] and not (tmp_path / "data").exists()
    assert data["page"] != "", "界面没有启动，窗口是空白的"  # None 表示这台电脑没有 WebView2
