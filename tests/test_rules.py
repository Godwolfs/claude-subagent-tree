"""规则文件和记忆文件的查找。"""

import json
import os

import pytest
from test_core import core_for, line

from claude_subagent_tree import rules


@pytest.fixture
def work(home, monkeypatch):
    """一个项目：上级、项目本身和子文件夹里都有规则文件，另有全局规则和记忆。"""
    monkeypatch.setenv("ProgramFiles", str(home / "none"))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    cwd = home / "work" / "shop"
    for name in ("claude/CLAUDE.md", "claude/rules/a/style.md", "claude/projects/p/memory/MEMORY.md", ".codex/AGENTS.md", "work/AGENTS.md", "work/shop/CLAUDE.md",
                 "work/shop/.claude/rules/test.md", "work/shop/.claude/rules/skip.txt", "work/shop/web/CLAUDE.md", "work/shop/node_modules/x/CLAUDE.md",
                 "work/shop/.claude/agent-memory/reviewer/MEMORY.md", "claude/projects/gone/memory/old.md"):
        path = home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("内容", encoding="utf-8")
    (home / "claude" / "projects" / "p" / "s1.jsonl").write_text(line("user", "00:01", "你好", cwd=str(cwd)) + "\n", encoding="utf-8")
    return cwd


def found(group, kind, home):
    """只看测试目录里的：它的上级是本机真实的文件夹，那里可能也有规则文件。"""
    return [(os.path.relpath(f["path"], home).replace("\\", "/"), f["kind"]) for f in group[kind] if f["path"].startswith(str(home))]


def test_rules_and_memory_by_project(home, work):
    result = core_for(home).rules()
    everywhere, shop, gone = result["groups"]
    assert not result["partial"] and everywhere["title"] is None
    assert found(everywhere, "rules", home) == [("claude/CLAUDE.md", "all"), ("claude/rules/a/style.md", "all"), (".codex/AGENTS.md", "all")]
    assert (shop["title"], shop["path"]) == ("shop", str(work))
    assert found(shop, "rules", home) == [("work/shop/CLAUDE.md", "here"), ("work/shop/.claude/rules/test.md", "here"), ("work/AGENTS.md", "above"),
                                          ("work/shop/web/CLAUDE.md", "below")]
    assert found(shop, "memory", home) == [("claude/projects/p/memory/MEMORY.md", "memory"), ("work/shop/.claude/agent-memory/reviewer/MEMORY.md", "memory")]
    assert (gone["title"], gone["path"], len(gone["memory"])) == ("gone", None, 1)  # 会话已经删除，只剩记忆


def test_rules_of_one_session(home, work):
    """会话里的页签只列它所在的项目和全局的。"""
    core = core_for(home)
    assert [g["title"] for g in core.rules("s1")["groups"]] == [None, "shop"]
    assert [g["title"] for g in core.rules("没有这个会话")["groups"]] == [None]


def test_custom_memory_folder_and_time_limit(home, work, monkeypatch):
    (home / "notes").mkdir()
    (home / "notes" / "n.md").write_text("内容", encoding="utf-8")
    (home / "claude" / "settings.json").write_text(json.dumps({"autoMemoryDirectory": str(home / "notes")}), encoding="utf-8")
    monkeypatch.setattr(rules, "SECONDS", -1)
    result = core_for(home).rules()
    assert found(result["groups"][0], "memory", home) == [("notes/n.md", "memory")]
    assert result["partial"] and ("work/shop/CLAUDE.md", "here") in found(result["groups"][1], "rules", home)


def test_network_folders_are_not_visited(home, work, monkeypatch):
    monkeypatch.setattr(rules.os, "walk", lambda folder: pytest.fail(folder) if str(folder).startswith("\\\\") else iter(()))
    result = rules.collect(home / "claude" / "projects", {"p": [r"\\server\share\shop"]})
    assert [g["title"] for g in result["groups"]] == [None]
