import json
import os

import pytest

from claude_subagent_tree import files
from claude_subagent_tree.main import load_prefs


@pytest.fixture
def opened(monkeypatch):
    calls = []
    monkeypatch.setattr(files.os, "startfile", lambda p: calls.append(("default", p)), raising=False)
    monkeypatch.setattr(files.subprocess, "Popen", lambda a, **k: calls.append(("run", a)))
    return calls


def test_resolve(tmp_path):
    (tmp_path / "a b.md").write_text("x", encoding="utf-8")
    full = str(tmp_path / "a b.md")
    for text in (full, full + ":12", full + "#L3-L9", "a b.md", "a%20b.md", "file:///" + full.replace("\\", "/").replace(" ", "%20")):
        assert files.resolve(text, str(tmp_path)) == full
    for text in ("\\\\server\\share\\a.md", "//server/share", "https://example.com/a.md", "missing.md", "word", "/a b.md"):
        assert files.resolve(text, str(tmp_path)) is None


@pytest.mark.parametrize("name", ["a.exe", "a.EXE", "a.lnk", "a.docm", "a.doc", "a.XLS", "a.ppt", "a.exe.", "a.md:x.exe"])
def test_programs_are_never_opened(tmp_path, opened, monkeypatch, name):
    monkeypatch.setattr(files.os.path, "exists", lambda p: True)
    monkeypatch.setattr(files.os.path, "isdir", lambda p: False)
    assert files.open_path(str(tmp_path / name))["code"] == "blocked"
    assert opened == []


def test_open_uses_editor_for_scripts(tmp_path, opened):
    for name in ("run.bat", "a.py", "a.md"):
        (tmp_path / name).write_text("x", encoding="utf-8")
        assert files.open_path(str(tmp_path / name))["ok"]
    assert [kind for kind, _ in opened] == ["run", "run", "default"]
    assert opened[0][1][0].lower().endswith(("code.exe", "notepad.exe"))
    assert files.open_path("\\\\server\\a.md")["code"] == "network"
    assert files.open_path("a.md")["code"] == "missing"


def test_reveal_falls_back_to_parent(tmp_path, opened):
    assert files.reveal(str(tmp_path / "gone" / "x.md"))["path"] == str(tmp_path)
    (tmp_path / "x.md").write_text("x", encoding="utf-8")
    files.reveal(str(tmp_path / "x.md"))
    assert opened[-1][1] == f'explorer.exe /select,"{tmp_path / "x.md"}"'


def test_folder_names_with_commas_are_quoted(tmp_path, opened):
    folder = tmp_path / "a,b"
    folder.mkdir()
    files.open_path(str(folder))
    files.reveal(str(folder / "gone" / "x.md"))
    files.open_path(tmp_path.anchor)
    assert [a for _, a in opened] == [f'explorer.exe "{folder}"'] * 2 + [f"explorer.exe {tmp_path.anchor}"]


def test_preview(tmp_path):
    (tmp_path / "gbk.txt").write_bytes("中文内容".encode("gb18030"))
    (tmp_path / "bin.dat").write_bytes(b"a\0b")
    assert files.preview(str(tmp_path / "gbk.txt"))["text"] == "中文内容"
    assert files.preview(str(tmp_path / "bin.dat"))["kind"] == "binary"
    assert files.preview(str(tmp_path / "none"))["kind"] == "missing"
    assert files.preview(str(tmp_path))["kind"] == "dir"


def test_changed_between(tmp_path):
    for name, stamp in (("in.txt", 1000), ("out.txt", 5000), ("node_modules/x.js", 1000)):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("x", encoding="utf-8")
        os.utime(path, (stamp, stamp))
    assert [os.path.basename(f["path"]) for f in files.changed_between(str(tmp_path), 990, 1010)["files"]] == ["in.txt"]


def test_prefs_ignore_invalid_values(tmp_path):
    path = tmp_path / "prefs.json"
    assert load_prefs(path)["theme"] == "auto"
    path.write_text(json.dumps({"theme": "dark", "font": 999, "其他": 1}, ensure_ascii=False), encoding="utf-8")
    assert load_prefs(path) == {"lang": "auto", "theme": "dark", "font": 100, "click": "panel", "brief": False,
                                    "sort": "last", "up": False, "group": "folder", "aside": True, "side": 0, "panel": 0}


def test_pane_prefs_keep_only_usable_widths(tmp_path):
    path = tmp_path / "prefs.json"
    path.write_text(json.dumps({"side": 320, "panel": 900, "aside": False}), encoding="utf-8")
    assert {k: load_prefs(path)[k] for k in ("side", "panel", "aside")} == {"side": 320, "panel": 900, "aside": False}
    path.write_text(json.dumps({"side": 20, "panel": "900", "aside": "no"}), encoding="utf-8")
    assert {k: load_prefs(path)[k] for k in ("side", "panel", "aside")} == {"side": 0, "panel": 0, "aside": True}


@pytest.mark.parametrize("path", ["//a/b.md", "\\\\a\\b.md", "\\??\\UNC\\a\\b.md", "/??/UNC/a/b.md"])
def test_network_paths_are_not_visited(path, monkeypatch):
    monkeypatch.setattr(files.os, "stat", lambda *a, **k: pytest.fail("访问了网络路径"))
    assert files.is_network(path) and not files.describe(path)["exists"] and not files.open_path(path)["ok"]


@pytest.mark.parametrize("quote", ['"', "'", "`"])
def test_written_path_may_contain_spaces(tmp_path, quote):
    path = tmp_path / "John Smith" / "out.md"
    path.parent.mkdir()
    path.write_text("x", encoding="utf-8")
    now = path.stat().st_mtime
    assert files.written_by(f"echo x > {quote}{path}{quote}", str(tmp_path), now - 1, now + 1, {}) == [str(path)]
