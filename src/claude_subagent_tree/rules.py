"""找出各级规则文件和记忆文件，只列出位置，不改动内容。

规则文件：Claude Code 的 CLAUDE.md、CLAUDE.local.md 和 .claude/rules，Codex 的 AGENTS.md，Gemini 的 GEMINI.md。
记忆文件：Claude 的自动记忆（每个项目的 memory 文件夹）和子代理的持久记忆。
位置依据 https://code.claude.com/docs/en/memory
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from . import files

NAMES = ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "AGENTS.override.md", ".claude/AGENTS.md", "GEMINI.md")
SKIP = {"node_modules", "venv", "env", "dist", "build", "target", "__pycache__", "site-packages"}  # 依赖和生成的文件，不会有自己写的规则
DEPTH, SECONDS = 4, 3.0  # 在项目里往下找几层；所有项目合计最多找多久


def collect(projects: Path, folders: dict[str, list[str]]) -> dict[str, Any]:
    """projects 是 Claude Code 存放会话的文件夹；folders 是其中每个项目用过的工作目录，最近用过的在前。

    partial 表示子文件夹太多，没有找完。
    """
    config, seen, end = projects.parent, set[str](), time.monotonic() + SECONDS
    codex = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")

    def take(paths: Iterable[Path], kind: str) -> list[dict[str, Any]]:
        out = []
        for path in paths:
            key = os.path.normcase(os.path.abspath(path))
            if key not in seen and (info := files.describe(str(path)))["exists"] and not info["is_dir"]:
                seen.add(key)
                out.append(info | {"kind": kind})
        return out

    managed = Path(os.environ.get("ProgramFiles") or "C:/Program Files") / "ClaudeCode" / "CLAUDE.md"
    groups = [{"title": None, "path": None,
               "rules": take([managed, config / "CLAUDE.md", *_under(config / "rules"), codex / "AGENTS.md", codex / "AGENTS.override.md",
                              Path.home() / ".gemini" / "GEMINI.md"], "all"),
               "memory": take([*_under(_custom_memory(config)), *_under(config / "agent-memory")], "memory")}]
    shared, partial = set(seen), False
    for name, cwds in folders.items():
        seen = set(shared)  # 上级文件夹里的规则对几个项目都有效，每个项目都列出
        cwds = [c for c in cwds if not files.is_network(c) and os.path.isdir(c)]
        rules, memory = [], take(_under(projects / name / "memory"), "memory")
        for cwd in map(Path, cwds):
            rules += take(_of(cwd), "here")
            memory += take([p for kind in ("agent-memory", "agent-memory-local") for p in _under(cwd / ".claude" / kind)], "memory")
        for cwd in map(Path, cwds):
            rules += take((p for above in cwd.parents if above != above.parent for p in _of(above)), "above")
        for cwd in cwds:
            below, cut = _below(cwd, end)
            rules, partial = rules + take(below, "below"), partial or cut
        if rules or memory:
            groups.append({"title": os.path.basename(cwds[0]) or cwds[0] if cwds else name, "path": cwds[0] if cwds else None, "rules": rules, "memory": memory})
    return {"groups": groups, "partial": partial}


def _of(folder: Path) -> Iterator[Path]:
    """直接属于一个文件夹的规则文件。"""
    yield from (folder / n for n in NAMES)
    yield from _under(folder / ".claude" / "rules")


def _under(folder: Path | None) -> list[Path]:
    """文件夹里各层的 md 文件。"""
    return sorted(Path(base) / n for base, _, names in os.walk(folder) for n in names if n.lower().endswith(".md")) if folder else []


def _below(cwd: str, end: float) -> tuple[list[Path], bool]:
    """子文件夹里的规则文件，以及是否因为超时没有找完。"""
    found, top = [], cwd.rstrip("\\/").count(os.sep)
    for base, dirs, names in os.walk(cwd):
        if time.monotonic() > end:
            return found, True
        if base != cwd and (".claude" in dirs or not set(NAMES).isdisjoint(names)):
            found += _of(Path(base))
        dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in SKIP] if base.rstrip("\\/").count(os.sep) - top < DEPTH else []
    return found, False


def _custom_memory(config: Path) -> Path | None:
    """用户在 settings.json 里另外指定的自动记忆文件夹。"""
    try:
        value = json.loads((config / "settings.json").read_text(encoding="utf-8")).get("autoMemoryDirectory")
    except (OSError, ValueError, AttributeError):
        return None
    return Path(value).expanduser() if isinstance(value, str) and value and not files.is_network(value) else None
