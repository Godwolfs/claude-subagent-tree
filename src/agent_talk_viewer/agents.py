"""从 APP 里直接向 codex（GPT）或 agy（Gemini）发消息：找到命令行工具、拼参数、启动任务。

参数写法取自作者的 codex-cli-mcp 和 agy-cli-mcp（MIT）。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import runner
from .jobs import job_roots

# agy 只能从命令行读取提示词，而 Windows 命令行最长 32767 个字符，更长的写进文件让它去读
MAX_INLINE_PROMPT = 20000
READ_ONLY_NOTE = "\n\n（只读：不要新建、修改或删除任何文件，也不要运行会改动系统的命令。）"
READ_ONLY_NOTE_EN = "\n\n(Read only: do not create, change or delete any files, and do not run commands that change the system.)"


class LaunchError(Exception):
    """带错误码的启动失败，界面按错误码显示说明。"""


def _direct(path: str) -> list[str]:
    """脚本包装要经过 cmd.exe：提示词会在换行处截断，里面的 & 之后还可能被当成命令执行，所以不启动。"""
    if Path(path.rstrip(" .")).suffix.lower() in {".cmd", ".bat", ".ps1"}:  # Windows 会忽略末尾的点和空格
        raise LaunchError("wrapper")
    return [path]


def codex_base() -> list[str]:
    override = os.environ.get("CODEX_BIN")
    if override:
        prefix = {".js": shutil.which("node") or "node", ".py": sys.executable}.get(Path(override).suffix.lower())
        if prefix:
            return [prefix, override]
    found = override or shutil.which("codex")
    if not found:
        raise LaunchError("no_codex")
    # npm 安装的 codex 是 .cmd 包装，多行参数经过 cmd.exe 不可靠，所以直接用 node 运行 codex.js
    npm_dir = Path(found).parent
    js = npm_dir / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
    if js.is_file() and Path(found).suffix.lower() in {".cmd", ".ps1", ".bat", ""}:
        node = npm_dir / "node.exe"
        return [str(node) if node.is_file() else (shutil.which("node") or "node"), str(js)]
    return _direct(found)


def agy_base() -> list[str]:
    override = os.environ.get("AGY_BIN")
    if override:
        return [sys.executable, override] if override.lower().endswith(".py") else _direct(override)
    found = shutil.which("agy")
    if not found:
        raise LaunchError("no_agy")
    return _direct(found)


def codex_args(job: Path, *, conversation: str | None, cwd: str, write: bool, model: str | None) -> list[str]:
    sandbox = "workspace-write" if write else "read-only"
    args = ["exec", *(["resume"] if conversation else []), "--json", "-o", str(job / "last_message.txt")]
    if model:
        args += ["-m", model]
    if conversation:  # resume 没有 -s 和 -C，沙箱只能用配置项传
        args += ["-c", f'sandbox_mode="{sandbox}"']
    else:
        args += ["-s", sandbox, "-C", cwd]
    args += ["-c", 'approval_policy="never"', "--skip-git-repo-check"]
    return args + ([conversation] if conversation else []) + ["-"]


def agy_args(job: Path, prompt: str, *, conversation: str | None, write: bool, model: str | None) -> list[str]:
    extra = []
    if len(prompt) > MAX_INLINE_PROMPT:
        path = job / "prompt.md"
        path.write_text(prompt, encoding="utf-8")
        extra.append(f"--add-dir={job}")
        prompt = f"完整的消息在文件 {path} 里（太长，无法直接传入）。先读完整个文件，再按其中的内容回答。"
    args = [f"--print={prompt}", "--output-format", "stream-json", "--print-timeout", "0s"]
    if conversation:
        args.append(f"--conversation={conversation}")
    if model:
        args.append(f"--model={model}")
    if write:
        args.append("--dangerously-skip-permissions")
    return args + extra


def send(agent: str, prompt: str, *, discussion: str, cwd: str, conversation: str | None = None, write: bool = False,
         model: str | None = None) -> str:
    """启动一条消息对应的任务，返回任务编号。"""
    if not os.path.isdir(cwd):
        raise LaunchError("cwd")
    base = codex_base() if agent == "codex" else agy_base()
    root = next(path for source, who, path in job_roots() if source == f"{agent}-cli-mcp" and who == agent)
    kind = ("resume" if conversation else "exec") if agent == "codex" else ("continue" if conversation else "run")
    job = None
    try:
        job = runner.prepare_job(root, kind, {"prompt_preview": prompt[:200], "session_ref": conversation,
                                              "viewer": {"discussion": discussion, "prompt": prompt}})
        if agent == "codex":
            argv = base + codex_args(job, conversation=conversation, cwd=cwd, write=write, model=model)
            stdin, markers = prompt, ['"type":"turn.completed"', '"type":"turn.failed"']
        else:
            # agy 没有强制只读的沙箱：不跳过它的权限检查，并在提示词里说明
            text = prompt if write else prompt + (READ_ONLY_NOTE if re.search(r"[\u4e00-\u9fff]", prompt) else READ_ONLY_NOTE_EN)  # 跟提问用同一种语言，不影响回答的语言
            argv = base + agy_args(job, text, conversation=conversation, write=write, model=model)
            stdin, markers = "", ['"event":"result"']
        runner.start_job(job, argv, cwd=cwd, stdin_text=stdin, done_markers=markers)
    except (OSError, ValueError) as exc:
        if job:
            _mark_failed(job, str(exc))
        raise LaunchError("start" if isinstance(exc, runner.StartError) else "record") from exc
    return job.name


def _mark_failed(job: Path, reason: str) -> None:
    """把确定没有执行的任务标为失败。连这也写不了时删掉它，否则会一直显示为进行中。"""
    try:
        runner.write_json(job / "exit.json", {"exit_code": None, "finished_at": runner.now_iso(), "start_error": reason})
    except OSError:
        shutil.rmtree(job, ignore_errors=True)


def _run(argv: list[str], timeout: float = 60) -> str:
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    except OSError:
        return ""
    try:
        out = proc.communicate("", timeout=timeout)[0]
    except subprocess.TimeoutExpired:
        # 只结束 node 不够，它启动的 codex 还占着输出管道，会一直等下去
        runner.kill_tree(proc.pid)
        return ""
    except OSError:
        return ""
    return out if proc.returncode == 0 else ""


def models(agent: str) -> dict[str, Any]:
    """工具是否已安装，以及可选的模型。"""
    try:
        base = codex_base() if agent == "codex" else agy_base()
    except LaunchError:
        return {"installed": False, "models": []}
    out: list[dict[str, str]] = []
    if agent == "codex":
        try:
            data = json.loads(_run([*base, "debug", "models"]))
        except ValueError:
            data = {}
        for m in (data.get("models") or []) if isinstance(data, dict) else []:
            if m.get("slug") and m.get("visibility") in (None, "list"):
                out.append({"id": m["slug"], "name": m.get("display_name") or m["slug"]})
    else:
        for line in _run([*base, "models"]).splitlines():
            if "\t" in line:
                mid, name = line.split("\t", 1)
                out.append({"id": mid.strip(), "name": name.strip()})
    return {"installed": True, "models": out}
