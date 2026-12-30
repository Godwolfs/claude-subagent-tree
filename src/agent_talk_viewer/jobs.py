"""读取 codex / agy 各版 MCP 在本机留下的任务记录，统一成同一种结构。只读，不修改任何记录。

支持的目录：
    ~/.codex-cli-mcp/jobs/<job>     codex-cli-mcp（可用 CODEX_CLI_MCP_HOME 改位置）
    ~/.agy-cli-mcp/jobs/<job>       agy-cli-mcp（可用 AGY_CLI_MCP_HOME 改位置）
    ~/.cli-mcp/jobs/{codex,agy}/<job>  上面两个的早期合并版
    ~/.agy-mcp/sessions/<job>       更早的 agy-mcp

没有任务目录的调用（例如官方 codex mcp-server）由 sessions.py 从 Claude 会话记录还原。
"""

from __future__ import annotations

import json
import os
import re
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .runner import epoch, process_state

MAX_OUTPUT = 6000  # 单条命令输出最多保留的字符数，完整内容在任务目录里
FINISHED = {"completed", "failed", "cancelled", "timed_out", "lost"}
_TRANSIENT = re.compile(r"^\s*(Reconnecting|Re-connecting|Retrying)", re.IGNORECASE)
_AGY_WRITE = {"write_file": "write", "write_to_file": "write", "create_file": "add", "edit_file": "update",
              "replace_file_content": "update", "multi_replace_file_content": "update", "delete_file": "delete"}
_PATH_KEYS = ("Path", "path", "TargetFile", "file_path", "AbsolutePath", "FilePath")


def job_roots() -> list[tuple[str, str, Path]]:
    """返回 (来源, 对方, 目录)。"""
    home = Path.home()
    codex = Path(os.environ.get("CODEX_CLI_MCP_HOME") or home / ".codex-cli-mcp").expanduser()
    agy = Path(os.environ.get("AGY_CLI_MCP_HOME") or home / ".agy-cli-mcp").expanduser()
    return [
        ("codex-cli-mcp", "codex", codex / "jobs"),
        ("agy-cli-mcp", "agy", agy / "jobs"),
        ("cli-mcp", "codex", home / ".cli-mcp" / "jobs" / "codex"),
        ("cli-mcp", "agy", home / ".cli-mcp" / "jobs" / "agy"),
        ("agy-mcp", "agy", home / ".agy-mcp" / "sessions"),
    ]


def read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


# 记录由别的程序写入，字段类型不一定符合约定；类型不对时当作没有这一项
def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _opt(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _text(value: Any) -> str:
    """正文类内容：不是文字时转成 JSON 显示，不丢掉。"""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False) if value else ""


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def iter_events(path: Path) -> Iterator[dict[str, Any]]:
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    obj = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if isinstance(obj, dict):
                    yield obj
    except OSError:
        return


def pid_alive(pid: Any, started: Any = None, **limits: float) -> bool:
    """任务的进程是否还在运行。编号已分给别的程序时算不在；记录里没有开始时间、无法核对时，只看编号是否存在。"""
    return process_state(pid, epoch(started), **limits) in ("ours", "unknown")


def clip(text: Any, limit: int = MAX_OUTPUT) -> str:
    text = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n…（中间省略 {len(text) - limit} 个字符）…\n{text[-half:]}"


def _arg_value(argv: list[str], *names: str) -> str | None:
    for i, arg in enumerate(argv):
        for name in names:
            if arg == name and i + 1 < len(argv):
                return argv[i + 1]
            if name.startswith("--") and arg.startswith(name + "="):
                return arg[len(name) + 1:]
    return None


def new_job(key: str, source: str, agent: str, job_id: str) -> dict[str, Any]:
    return {"key": key, "id": job_id, "source": source, "agent": agent, "kind": None, "status": "completed",
            "cwd": None, "created": None, "finished": None, "model": None, "conversation": None, "prompt": "",
            "final": "", "structured": None, "items": [], "files": [], "error": None, "usage": None, "dir": None,
            "viewer": None}  # viewer：由本 APP 发起时所属的讨论


def _add_file(job: dict[str, Any], path: Any, kind: str) -> None:
    if not isinstance(path, str) or not path:
        return
    if job["cwd"] and not re.match(r"^([A-Za-z]:|[\\/])", path):
        path = os.path.join(job["cwd"], path)
    path = os.path.normpath(path)
    for item in job["files"]:
        if os.path.normcase(item["path"]) == os.path.normcase(path):
            # 先新建后修改仍算新建；删除以最后一次为准
            if kind == "delete" or item["kind"] == "delete":
                item["kind"] = kind
            return
    job["files"].append({"path": path, "kind": kind})


# ---------------------------------------------------------------------------
# codex 事件
# ---------------------------------------------------------------------------


def parse_codex(job: dict[str, Any], stdout: Path) -> None:
    errors: list[str] = []
    messages: list[str] = []
    for ev in iter_events(stdout):
        kind = ev.get("type")
        if kind == "thread.started":
            job["conversation"] = _opt(ev.get("thread_id"))
        elif kind == "turn.completed":
            job["usage"] = ev.get("usage")
        elif kind in ("turn.failed", "error"):
            err = ev.get("error")
            msg = _text(ev.get("message") or (err.get("message") if isinstance(err, dict) else err))
            if msg and not _TRANSIENT.match(msg) and msg not in errors:
                errors.append(msg)
        elif kind == "item.completed":
            item = _dict(ev.get("item"))
            itype = item.get("type")
            if itype == "agent_message":
                messages.append(_text(item.get("text")))
                job["items"].append({"type": "message", "text": messages[-1]})
            elif itype == "reasoning":
                job["items"].append({"type": "reasoning", "text": _text(item.get("text"))})
            elif itype == "command_execution":
                job["items"].append({"type": "command", "title": _text(item.get("command")),
                                     "output": clip(item.get("aggregated_output") or ""),
                                     "ok": item.get("exit_code") in (0, None)})
            elif itype == "file_change":
                for ch in map(_dict, _list(item.get("changes"))):
                    path, change = _opt(ch.get("path")), _opt(ch.get("kind"))
                    if not path:
                        continue
                    _add_file(job, path, change or "update")
                    job["items"].append({"type": "file", "path": path, "kind": change,
                                         "ok": item.get("status") != "failed"})
            elif itype == "mcp_tool_call":
                args = item.get("arguments")
                job["items"].append({"type": "tool", "title": f"{item.get('server')} / {item.get('tool')}",
                                     "input": clip(args) if args else "",
                                     "output": clip(item.get("result") or item.get("error") or ""),
                                     "ok": item.get("status") != "failed"})
            elif itype == "web_search":
                job["items"].append({"type": "tool", "title": "web_search", "input": _text(item.get("query")),
                                     "output": "", "ok": True})
            elif itype == "error":
                errors.append(_text(item.get("message")))
    job["final"] = read_text(stdout.parent / "last_message.txt").strip() or (messages[-1] if messages else "")
    job["error"] = "\n".join(e for e in errors if e) or None


# ---------------------------------------------------------------------------
# agy 事件（stream-json）
# ---------------------------------------------------------------------------


def _agy_tool_item(su: dict[str, Any]) -> dict[str, Any]:
    name = _text(su.get("tool_name")) or "tool"
    info = _dict(su.get("tool_info"))
    params = info.get("parameters") or {}
    err = info.get("error") or {}
    title = name
    if isinstance(params, dict):
        main = params.get("CommandLine") or next((params[k] for k in _PATH_KEYS if params.get(k)), None)
        if main:
            title = f"{name}  {main}"
    if _dict(su.get("subagent_info")):
        subs = [_dict(s) for s in _list(su["subagent_info"].get("subagents"))]
        return {"type": "tool", "title": f"{name}  " + "、".join(str(s.get("role") or "") for s in subs),
                "input": clip("\n\n".join(_text(s.get("initial_prompt")) for s in subs)), "output": "",
                "ok": su.get("state") != "ERROR"}
    return {"type": "tool", "title": title, "input": clip(params) if params else "",
            "output": clip(info.get("output") or (err.get("message") if isinstance(err, dict) else err) or ""),
            "ok": su.get("state") != "ERROR"}


def parse_agy(job: dict[str, Any], stdout: Path) -> None:
    order: list[tuple[str, str]] = []
    texts: dict[tuple[str, str], str] = {}
    tools: dict[tuple[str, str], dict[str, Any]] = {}
    result: dict[str, Any] = {}
    for ev in iter_events(stdout):
        kind = ev.get("event")
        if kind == "init":
            job["conversation"] = _opt(ev.get("conversation_id")) or job["conversation"]
            job["model"] = _opt(_dict(ev.get("init")).get("model")) or job["model"]
        elif kind == "result":
            result = _dict(ev.get("result"))
        elif kind == "error":
            job["error"] = clip(ev.get("error") or ev, 1500)
        elif kind == "step_update":
            su = _dict(ev.get("step_update"))
            step = (str(su.get("conversation_id")), str(su.get("step_index")))
            if step not in texts and step not in tools:
                order.append(step)
            if su.get("step_type") == "agent_response":
                texts[step] = texts.get(step, "") + _text(su.get("text_delta"))
            elif su.get("tool_name"):
                tools[step] = su
            elif step in order and step not in texts and step not in tools:
                order.remove(step)
    last = ""
    for step in order:
        if step in texts:
            text = texts[step].strip()
            if text:
                job["items"].append({"type": "message", "text": text})
                last = text
        elif step in tools:
            su = tools[step]
            name = _text(su.get("tool_name"))
            params = _dict(su.get("tool_info")).get("parameters") or {}
            item = _agy_tool_item(su)
            if name in _AGY_WRITE and isinstance(params, dict):
                path = next((params[k] for k in _PATH_KEYS if _opt(params.get(k))), None)
                if path:
                    item = {"type": "file", "path": path, "kind": _AGY_WRITE[name], "ok": item["ok"]}
                    if item["ok"]:
                        _add_file(job, path, _AGY_WRITE[name])
            job["items"].append(item)
    job["conversation"] = _opt(result.get("conversation_id")) or job["conversation"]
    job["final"] = last or _text(result.get("response"))
    job["structured"] = result.get("structured_output")
    job["usage"] = result.get("usage")
    if result.get("error"):
        job["error"] = clip(result["error"], 1500)
    elif result.get("status") not in (None, "SUCCESS"):
        job["error"] = str(result["status"])


# ---------------------------------------------------------------------------
# 任务目录
# ---------------------------------------------------------------------------


def _load_runner_job(job: dict[str, Any], d: Path) -> None:
    """codex-cli-mcp / agy-cli-mcp / cli-mcp 的目录格式。"""
    meta, runner, exit_info = read_json(d / "meta.json"), read_json(d / "runner.json"), read_json(d / "exit.json")
    argv = [str(a) for a in meta.get("argv") or []]
    job.update(id=_opt(meta.get("job_id")) or d.name, kind=_opt(meta.get("kind")), cwd=_opt(meta.get("cwd")),
               created=_opt(meta.get("created_at")), finished=_opt(exit_info.get("finished_at")),
               conversation=_opt(meta.get("session_ref")), model=_arg_value(argv, "-m", "--model"))
    job["prompt"] = _arg_value(argv, "--print", "--prompt") or read_text(d / "stdin.txt") or _text(meta.get("prompt_preview"))
    viewer = meta.get("viewer")
    if isinstance(viewer, dict) and viewer.get("discussion"):
        job["viewer"] = str(viewer["discussion"])
        job["prompt"] = _text(viewer.get("prompt")) or job["prompt"]
    (parse_codex if job["agent"] == "codex" else parse_agy)(job, d / "stdout.txt")
    if exit_info:
        if (d / "cancel.flag").exists() or exit_info.get("cancelled"):
            job["status"] = "cancelled"
        elif exit_info.get("timed_out"):
            job["status"] = "timed_out"
        else:
            job["status"] = "completed" if exit_info.get("exit_code") == 0 else "failed"
        job["error"] = job["error"] or _text(exit_info.get("start_error")) or None
    elif pid_alive(runner.get("runner_pid"), runner.get("started_at")):
        job["status"] = "running"
    else:
        job["status"] = "lost" if runner else "running"
    if job["status"] == "completed":
        if job["error"] and not job["final"]:
            job["status"] = "failed"
    elif job["status"] == "failed" and not job["error"]:
        job["error"] = clip(read_text(d / "stderr.txt").strip(), 1500) or None


def known_status(status: Any, final: str) -> str:
    """别的工具写的状态名不统一，换成本程序认识的；认不出来的，有回复算完成，没有算中断。"""
    if status == "error":
        return "failed"
    return status if isinstance(status, str) and status in FINISHED | {"running"} else "completed" if final else "lost"


def _load_legacy_job(job: dict[str, Any], d: Path) -> None:
    """早期 agy-mcp 的目录格式：没有工具调用明细，只有回复文字。"""
    meta = read_json(d / "meta.json")
    req = _dict(meta.get("request"))
    status = _opt(meta.get("status")) or "lost"
    # updated_at 在写下进程编号之后还会更新，比它更晚创建的进程一定不是这个任务的
    if status == "running" and not pid_alive(meta.get("pid"), meta.get("updated_at"), early=float("inf")):
        status = "lost"
    job.update(id=_opt(meta.get("job_id")) or d.name, kind=_opt(req.get("mode")), status=status, cwd=_opt(meta.get("cwd")),
               created=_opt(meta.get("started_at")), finished=_opt(meta.get("finished_at")),
               conversation=_opt(meta.get("session_id")) or _opt(req.get("session_id")), model=_opt(req.get("model")),
               prompt=_text(req.get("prompt")), error=_text(meta.get("error")) or None)
    errors = []
    for ev in iter_events(d / "events.jsonl"):
        text = _text(ev.get("text"))
        if ev.get("type") == "assistant" and text:
            job["items"].append({"type": "message", "text": text})
            job["final"] = text
        elif ev.get("type") == "error" and text and text not in errors:
            errors.append(text)
    job["final"] = job["final"] or read_text(d / "stdout.log").strip()
    job["status"] = status = known_status(status, job["final"])
    if errors and status != "completed":
        job["error"] = clip("\n".join(errors), 1500)
    job["finished"] = job["finished"] or (_opt(meta.get("updated_at")) if status in FINISHED else None)
    for art in _list(meta.get("artifacts")):
        _add_file(job, art if isinstance(art, str) else _dict(art).get("path"), "write")


class JobStore:
    """带缓存的任务读取：文件没变就不重新解析。"""

    def __init__(self, roots: list[tuple[str, str, Path]] | None = None) -> None:
        self._roots = roots
        self._cache: dict[str, tuple[Any, dict[str, Any]]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _signature(d: Path) -> tuple[Any, ...]:
        sig, base = [], str(d) + os.sep  # 任务多时逐个拼 Path 较慢
        for name in ("meta.json", "stdout.txt", "events.jsonl", "exit.json", "runner.json", "last_message.txt", "cancel.flag"):
            try:
                st = os.stat(base + name)
                sig.append((st.st_size, st.st_mtime_ns))
            except OSError:
                sig.append(None)
        return tuple(sig)

    def refresh(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            alive: dict[str, tuple[Any, dict[str, Any]]] = {}
            for source, agent, root in self._roots if self._roots is not None else job_roots():
                try:
                    dirs = [Path(e.path) for e in os.scandir(root) if e.is_dir()]
                except OSError:
                    continue
                for d in dirs:
                    key = f"{source}/{agent}/{d.name}"
                    sig = self._signature(d)
                    if sig[0] is None:
                        continue
                    old = self._cache.get(key)
                    # 运行中的任务每次都要重查进程是否还在
                    if old and old[0] == sig and old[1]["status"] != "running":
                        alive[key] = old
                        continue
                    job = new_job(key, source, agent, d.name)
                    job["dir"] = str(d)
                    try:
                        (_load_legacy_job if source == "agy-mcp" else _load_runner_job)(job, d)
                    except (TypeError, ValueError, AttributeError, KeyError) as exc:
                        job["error"] = f"任务记录格式无法识别：{exc}"
                    alive[key] = (sig, job)
            self._cache = alive
            return {k: v[1] for k, v in alive.items()}


def summary(job: dict[str, Any]) -> dict[str, Any]:
    """列表用的精简信息。"""
    keep = ("key", "id", "source", "agent", "kind", "status", "cwd", "created", "finished", "model", "conversation", "error")
    out = {k: job[k] for k in keep}
    out["preview"] = " ".join(job["prompt"][:400].split())[:160]
    out["files"] = len(job["files"])
    out["mine"] = job["viewer"] is not None
    return out
