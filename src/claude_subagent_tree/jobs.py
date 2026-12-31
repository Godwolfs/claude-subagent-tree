"""读取 codex / agy 各版 MCP 在本机留下的任务记录，统一成同一种结构。只读，不修改任何记录。

支持的目录：
    ~/.codex-cli-mcp/jobs/<job>     codex-cli-mcp（可用 CODEX_CLI_MCP_HOME 改位置）
    ~/.agy-cli-mcp/jobs/<job>       agy-cli-mcp（可用 AGY_CLI_MCP_HOME 改位置）
    ~/.cli-mcp/jobs/{codex,agy}/<job>  上面两个的早期合并版
    ~/.agy-mcp/sessions/<job>       更早的 agy-mcp

没有任务目录的调用（例如官方 codex mcp-server）由 sessions.py 从 Claude 会话记录还原。
codex 任务没有写明模型、强度或用量时，从 Codex 自己的会话文件（~/.codex/sessions，可用 CODEX_HOME 改位置）补上；
较早的会话文件会被 Codex 压缩成 .jsonl.zst，两种都能读。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import zstandard

from .runner import epoch, process_state

MAX_OUTPUT = 6000  # 单条命令输出最多保留的字符数，完整内容在任务目录里
FINISHED = {"completed", "failed", "cancelled", "timed_out", "lost"}
_TRANSIENT = re.compile(r"^\s*(Reconnecting|Re-connecting|Retrying)", re.IGNORECASE)
_AGY_WRITE = {"write_file": "write", "write_to_file": "write", "create_file": "add", "edit_file": "update",
              "replace_file_content": "update", "multi_replace_file_content": "update", "delete_file": "delete"}
_EFFORT = re.compile(r"(?:-|\s+)\(?(minimal|low|medium|high|xhigh)\)?$", re.IGNORECASE)  # agy 把思考强度写在模型名后面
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
            "cwd": None, "created": None, "finished": None, "model": None, "effort": None, "resumed": False, "conversation": None, "prompt": "",
            "final": "", "structured": None, "items": [], "files": [], "error": None, "usage": None, "dir": None,
            "viewer": None}  # viewer：由本 APP 发起时所属的讨论


def set_model(job: dict[str, Any], model: Any, effort: Any = None) -> None:
    """记下模型和思考强度；强度写在模型名后面的，拆成两项。"""
    model, effort = _opt(model), _opt(effort)
    if model and not effort and job["agent"] == "agy" and (found := _EFFORT.search(model)):
        model, effort = model[:found.start()], found[1]
    job["model"], job["effort"] = model, effort.lower() if effort else None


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


_codex_logs: dict[str, tuple[Any, dict[str, Any]]] = {}
_codex_files: tuple[Path | None, float, dict[str, Path]] = (None, 0.0, {})


def _codex_file(conversation: str) -> Path | None:
    """这个对话的会话文件。全部对话共用一次列出的结果；没找到时最多 2 秒、找到时最多 1 分钟重新列一次。"""
    global _codex_files
    root = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser() / "sessions"
    known, listed, table = _codex_files
    if known != root or time.monotonic() - listed > (60 if conversation in table and table[conversation].exists() else 2):
        found = sorted(root.glob("*/*/*/*.jsonl*"), key=lambda p: (p.suffix != ".zst", p.name))  # 同一个对话有几份时，没压缩的、较新的优先
        table = {m[1]: p for p in found if (m := re.fullmatch(r"rollout-[\d-]+T\d\d-\d\d-\d\d-(.+)\.jsonl(\.zst)?", p.name))}
        _codex_files = (root, time.monotonic(), table)
    return table.get(conversation)


def codex_log(conversation: str | None) -> dict[str, Any]:
    """Codex 自己的会话文件：turns 是每轮的 (时间, 模型, 强度)，totals 是每次请求后的 (时间, 累计用量)。找不到时都为空。"""
    empty: dict[str, Any] = {"turns": [], "totals": []}
    if not conversation:
        return empty
    try:
        path = _codex_file(conversation)
        if path is None:
            return empty
        stat = path.stat()
        sig, old = (str(path), stat.st_size, stat.st_mtime_ns), _codex_logs.get(conversation)
        if old and old[0] == sig:
            return old[1]
        out: dict[str, Any] = {"turns": [], "totals": []}
        with zstandard.open(path, "rt", encoding="utf-8", errors="replace") if path.suffix == ".zst" else path.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"turn_context"' not in line and '"token_count"' not in line:
                    continue
                try:
                    event = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                event = _dict(event)
                at, body = epoch(event.get("timestamp")), _dict(event.get("payload"))
                if at is None:
                    continue
                if event.get("type") == "turn_context":
                    out["turns"].append((at, _opt(body.get("model")), _opt(body.get("effort"))))
                elif body.get("type") == "token_count" and (total := _dict(_dict(body.get("info")).get("total_token_usage"))):
                    out["totals"].append((at, total))
    except (OSError, zstandard.ZstdError):
        return empty
    _codex_logs[conversation] = (sig, out)
    return out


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
               conversation=_opt(meta.get("session_ref")), model=_arg_value(argv, "-m", "--model"), resumed=bool(meta.get("session_ref")))
    job["prompt"] = _arg_value(argv, "--print", "--prompt") or read_text(d / "stdin.txt") or _text(meta.get("prompt_preview"))
    viewer = meta.get("viewer")
    if isinstance(viewer, dict) and viewer.get("discussion"):
        job["viewer"] = str(viewer["discussion"])
        job["prompt"] = _text(viewer.get("prompt")) or job["prompt"]
    (parse_codex if job["agent"] == "codex" else parse_agy)(job, d / "stdout.txt")
    set_model(job, job["model"], _arg_value(argv, "--effort") or next((a.partition("=")[2].strip("\"' ") for a in argv if a.startswith("model_reasoning_effort=")), None))
    if job["agent"] == "codex" and not (job["model"] and job["effort"]):  # 没有指定时用的是 Codex 自己的默认设置
        end = epoch(job["finished"]) or float("inf")
        if turn := next((x for x in reversed(codex_log(job["conversation"])["turns"]) if x[0] <= end + 1), None):
            set_model(job, job["model"] or turn[1], job["effort"] or turn[2])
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
               conversation=_opt(meta.get("session_id")) or _opt(req.get("session_id")), resumed=bool(req.get("session_id")), model=_opt(req.get("model")),
               prompt=_text(req.get("prompt")), error=_text(meta.get("error")) or None)
    set_model(job, job["model"])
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
    keep = ("key", "id", "source", "agent", "kind", "status", "cwd", "created", "finished", "model", "effort", "conversation", "error")
    out = {k: job[k] for k in keep}
    out["preview"] = " ".join(job["prompt"][:400].split())[:160]
    out["files"] = len(job["files"])
    out["mine"] = job["viewer"] is not None
    return out


# ---------------------------------------------------------------------------
# 用量
# ---------------------------------------------------------------------------


def _counts(agent: str, usage: Any) -> list[int] | None:
    """换成与 Claude 相同的口径：没用到缓存的输入、写入缓存、从缓存读取、输出、输出中的思考。没有记录用量时为 None。"""
    def number(name: str) -> int:
        value = _dict(usage).get(name)
        return int(value) if isinstance(value, (int, float)) and value > 0 else 0

    if agent == "codex":  # input_tokens 含缓存部分
        write, read = number("cache_write_input_tokens"), number("cached_input_tokens")
        out = [max(0, number("input_tokens") - write - read), write, read, number("output_tokens"), number("reasoning_output_tokens")]
    else:  # input_tokens 不含缓存部分
        out = [number("input_tokens"), 0, number("cache_read_tokens"), number("output_tokens"), number("thinking_tokens")]
    return out if any(out) else None


def spent(jobs: list[dict[str, Any]]) -> dict[str, list[int] | None]:
    """每个任务自己用了多少。两个命令行工具记下的都是整个对话到这时为止的累计值，续谈的要减去之前的。"""
    out: dict[str, list[int] | None] = {}
    talks: dict[Any, list[dict[str, Any]]] = {}
    for job in jobs:
        talks.setdefault((job["agent"], job["conversation"] or job["key"]), []).append(job)
    for (agent, conversation), group in talks.items():
        group.sort(key=lambda j: epoch(j["created"]) or 0)

        def logged(limit: float, agent: str = agent, conversation: str = conversation) -> list[int] | None:
            """Codex 会话文件里到这个时间为止的累计值。"""
            totals = codex_log(conversation)["totals"] if agent == "codex" else []
            return _counts(agent, next((x[1] for x in reversed(totals) if x[0] <= limit), None))

        before: list[int] | None = [0] * 5
        if group[0]["resumed"]:  # 更早的部分没有任务记录
            before = logged(epoch(group[0]["created"]) or 0) or (before if agent == "codex" and codex_log(conversation)["totals"] else None)
        for i, job in enumerate(group):
            now = _counts(agent, job["usage"])
            if now is None and job["source"] != "transcript":
                following = epoch(group[i + 1]["created"]) if i + 1 < len(group) else None
                now = logged((epoch(job["finished"]) or following or float("inf")) + 1)
            if now is None:
                out[job["key"]] = None
                continue
            if before is None:  # 不知道之前用了多少，这一次的也就算不出来
                out[job["key"]] = None
            else:
                own = now if sum(now[:4]) < sum(before[:4]) else [max(0, a - b) for a, b in zip(now, before, strict=True)]
                out[job["key"]] = own if any(own) else None
            before = now
    return out
