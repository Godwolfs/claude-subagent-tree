"""读取 Claude Code 的本机会话记录（~/.claude/projects/**/*.jsonl）。只读。

两步：
1. SessionIndex 扫一遍所有会话，找出哪些会话调用过 codex / agy，并给每个子代理记下摘要。会话文件只会
   追加，所以记住读到的位置，下次只读新增部分；结果存到缓存文件，重启后不用重扫。
2. EventReader 和 TranscriptReader 在用户点开某个会话或子代理时，才读出里面的内容。

子代理的记录在 <会话>/subagents/agent-<编号>.jsonl，同名的 .meta.json 写明由哪次调用、哪个上级派出。
"""

from __future__ import annotations

import contextlib
import functools
import itertools
import json
import logging
import os
import queue
import re
import subprocess
import sys
import threading
import time
import zlib
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any

from . import files, runner
from .jobs import clip, epoch, known_status, new_job, set_model

INDEX_VERSION = 9
HANDBACK = "SubagentHandback"  # 子代理用这个工具把结果交回上级；没有调用时，最后一段发言就是交回内容
PASSED = ("followup", "report", "note")  # 代理之间的往来：补发给下级、下级交回、收到的其他消息
CLAIMED = "claimed"  # 只在交回内容里提到、期间有变动的文件，依据比命令弱
PARALLEL_FROM = 200_000_000  # 要读的内容超过这么多字节时，用几个进程同时扫描
MAX_WORKERS = 4
SAVE_EVERY = 60  # 秒；缓存较大，正在使用 Claude 时不必每次有新内容都写一遍
MALFORMED = (ValueError, TypeError, AttributeError, KeyError)  # 单行记录的结构与预期不符，跳过这一行
log = logging.getLogger("claude_subagent_tree")
_TOOL = re.compile(rb'"mcp__[^"]*(?:codex|agy|antigravity|gemini)[^"]*"', re.IGNORECASE)
_PASSED = re.compile(rb'"origin":\{"kind":"(?:peer|coordinator)"')  # 代理之间传递的消息
_QUEUED = re.compile(rb'"origin":\{"kind":"human"')  # Claude 忙碌时用户发来的消息，记成 attachment
PASTED = {"image/png", "image/jpeg", "image/gif", "image/webp"}
ONLY_IMAGE = "[Image]"  # 只贴了图片、没有写字的消息
_HOOK = re.compile(rb'"attachment":\{"type":"(?:hook_|async_hook)|"subtype":"stop_hook_summary"')
_RESULT_OF = re.compile(rb'"tool_use_id":"([^"]+)"')
_JOB_ID = re.compile(rb"job_(?:\d{8}-\d{6}_[0-9a-f]{6}|\d{10}_[0-9a-f]{12})(?![0-9a-f])")
_STAMP = re.compile(rb'"timestamp":"(\d{4}-[^"]{10,30})"')
_CWD = re.compile(rb'"cwd":("(?:[^"\\]|\\.)*")')
_WRITERS = re.compile(rb'"name":"(?:Bash|PowerShell|Write|Edit|NotebookEdit)"')
_NOISE = re.compile(r"<(system-reminder|local-command-[a-z]+|command-[a-z]+)>.*?</\1>", re.DOTALL)
_REVIEW_TOPIC = re.compile(r"codex|gpt|gemini|agy|antigravity|三方|审阅|评审|复审|review", re.IGNORECASE)


def projects_dir() -> Path:
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(base).expanduser() if base else Path.home() / ".claude") / "projects"


def agent_of(tool: str) -> str | None:
    low = tool.lower()
    if not low.startswith("mcp__"):
        return None
    if "codex" in low:
        return "codex"
    return "agy" if any(k in low for k in ("agy", "antigravity", "gemini")) else None


def prompt_of(tool: str, args: Any) -> str | None:
    """是发起任务的调用就返回提示词，查状态、取结果之类的调用返回 None。"""
    if not isinstance(args, dict):
        return None
    for key, value in args.items():
        if key.lower() == "prompt" and isinstance(value, str):
            return value
    if tool.lower().endswith("_review"):
        return "代码审查：" + json.dumps(args, ensure_ascii=False)
    return None


def content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text") or "" for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def parse_reply(text: str) -> dict[str, Any]:
    """从 MCP 返回内容里取出回复；兼容 codex-cli-mcp、agy-cli-mcp、早期 agy-mcp 和官方 codex mcp-server。"""
    try:
        data = json.loads(text)
    except ValueError:
        return {"final": text}
    if not isinstance(data, dict):
        return {"final": text}
    final = next((data[k] for k in ("final_message", "response", "agent_messages", "content")
                  if isinstance(data.get(k), str) and data[k]), "")
    record = data.get("record") if isinstance(data.get("record"), dict) else {}
    out = {"job_id": data.get("job_id"), "final": final, "status": data.get("status") or record.get("status"),
           "conversation": next((data[k] for k in ("session_id", "conversation_id", "SESSION_ID", "threadId")
                                 if data.get(k)), None) or record.get("session_id"),
           "finished": data.get("finished_at") or record.get("finished_at"),
           "error": data.get("error") if isinstance(data.get("error"), str) else None,
           "files": [{"path": f["path"], "kind": f.get("kind") or "update"} for f in data.get("file_changes") or []
                     if isinstance(f, dict) and f.get("path")]}
    if out["status"] is None and data.get("success") is False:
        out["status"] = "failed"
    return out


def _new_record() -> dict[str, Any]:
    return {"offset": 0, "size": 0, "mtime": 0, "title": None, "auto_title": None, "cwd": None, "first": None,
            "last": None, "launches": {}, "pending": {}, "calls": [], "mentions": {}, "replies": {},
            "sub": None, "meta": {}, "meta_mtime": 0, "tail": None, "usage": {}, "counted": {}}


def _new_brief() -> dict[str, Any]:
    return {"task": "", "said": "", "handback": "", "start": None, "end": None, "tools": 0, "files": {}, "open": {}}


def _tail_of(line: bytes) -> list[int]:
    """已读部分末尾一小段的长度和校验值。Claude Code 撤回一条记录时会改写文件，靠它发现。"""
    return [len(line[-200:]), zlib.crc32(line[-200:])]


def _intact(path: str, offset: int, tail: list[int] | None) -> bool:
    """offset 之前的内容是否还是上次读到的样子。没有记下校验值时只看长度。"""
    with open(path, "rb") as fh:
        if os.fstat(fh.fileno()).st_size < offset:
            return False
        if not tail:
            return True
        fh.seek(offset - tail[0])
        return zlib.crc32(fh.read(tail[0])) == tail[1]


class SessionIndex:
    def __init__(self, root: Path | None = None, cache: Path | None = None) -> None:
        self.root = root or projects_dir()
        self.cache = cache
        self.files: dict[str, dict[str, Any]] = {}
        self.ready = False
        self.progress = 0.0
        self._dirty = False
        self._saved = float("-inf")
        self._lock = threading.Lock()
        if cache:
            try:
                data = json.loads(cache.read_text(encoding="utf-8", errors="surrogatepass"))
                if data.get("version") == INDEX_VERSION and data.get("root") == str(self.root):
                    self.files = data["files"]
            except (OSError, ValueError, KeyError, AttributeError):
                pass

    def refresh(self, session: str | None = None, tick: Callable[[], None] = lambda: None) -> bool:
        """读入新增内容；有变化时返回 True。session 是某场会话的记录路径，给出时只查它和它的子代理。

        首次扫描要读全部记录：先读主会话，读完就把子代理登记上，列表这时已经齐全；再从最近的开始读子代理。
        期间每隔一两秒更新一次 files 并调用 tick，让界面先显示已经读到的。
        """
        with self._lock:
            todo, seen, total = [], set(), 0
            if session is None:
                places = os.walk(self.root)
            else:
                folder, main = os.path.split(session)
                places = itertools.chain([(folder, [], [main])], os.walk(session.removesuffix(".jsonl")))
            for base, _dirs, names in places:
                for name in names:
                    if not name.endswith(".jsonl"):
                        continue
                    path = os.path.join(base, name)
                    try:
                        st = os.stat(path)
                    except OSError:
                        continue
                    seen.add(path)
                    rec = self.files.get(path)
                    if rec and rec["size"] == st.st_size and rec["mtime"] == st.st_mtime_ns:
                        continue
                    try:
                        if rec is None or not _intact(path, rec["offset"], rec.get("tail")):
                            rec = _new_record()
                    except OSError:
                        continue
                    todo.append((path, rec, st))
                    total += st.st_size - rec["offset"]
            files = {p: r for p, r in self.files.items() if session is not None or p in seen}
            changed = bool(todo) or len(files) != len(self.files)
            done, shown, kept = 0, time.monotonic(), time.monotonic()
            todo.sort(key=lambda x: (_is_sub(x[0]), -x[2].st_mtime_ns))
            mains = sum(not _is_sub(path) for path, _, _ in todo)  # 还没读完的主会话
            if not self.ready and not mains:
                _register(todo, files)
            before = {path: rec["offset"] for path, rec, _ in todo}
            workers = min(MAX_WORKERS, (os.cpu_count() or 1) // 2) if total > PARALLEL_FROM else 1
            for path, rec, st in _scan_all(todo, workers):
                listed = False
                if not _is_sub(path):
                    mains -= 1
                    listed = not self.ready and not mains
                if rec is not None:
                    rec["size"], rec["mtime"] = st.st_size, st.st_mtime_ns
                    files[path] = rec
                    done += rec["offset"] - before[path]
                    self.progress = done / total if total else 1.0
                    if rec["sub"] is not None:
                        _read_meta(path, rec)
                if listed:
                    _register(todo, files)
                if listed or (not self.ready and time.monotonic() - shown > 1.5):
                    self.files = dict(files)
                    tick()
                    shown = time.monotonic()
                    if self.cache and shown - kept > 10:  # 中途退出时，下次从这里接着扫描
                        self._save()
                        kept = time.monotonic()
            for path, rec in ((p, files[p]) for p in seen if p in files):
                changed |= rec["sub"] is not None and _read_meta(path, rec)
            self.files = files
            self._dirty |= changed
            if session is not None:
                return changed
            self.ready = True
            if self._dirty and self.cache and time.monotonic() - self._saved > SAVE_EVERY:
                self._save()
                self._dirty, self._saved = False, time.monotonic()
            return changed

    def _save(self) -> None:
        assert self.cache is not None
        try:
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": INDEX_VERSION, "root": str(self.root), "files": self.files},
                                      ensure_ascii=False), encoding="utf-8", errors="surrogatepass")
            os.replace(tmp, self.cache)
        except OSError:
            pass  # 缓存写不进去只影响下次启动速度

    @staticmethod
    def _scan(path: str, rec: dict[str, Any]) -> None:
        if rec["sub"] is None and _is_sub(path):
            rec["sub"] = _new_brief()
        seen: dict[str, Any] = {}
        ends = {"newest": b"", "said": b""}
        with open(path, "rb") as fh:
            fh.seek(rec["offset"])
            for line in fh:
                if not line.endswith(b"\n"):
                    break  # 最后一行还没写完，下次再读
                rec["offset"] += len(line)
                rec["tail"] = _tail_of(line)
                try:
                    _scan_line(rec, line, seen, ends)
                except MALFORMED:
                    log.debug("跳过格式异常的一行：%s", path, exc_info=True)
        for key, line in (("", ends["newest"]), ("said", ends["said"])):
            if line:
                with contextlib.suppress(*MALFORMED):
                    _read_brief(rec["sub"], key, line)


def _is_sub(path: str) -> bool:
    return "subagents" in Path(path).parts


def _register(todo: list[tuple[str, dict[str, Any], os.stat_result]], found: dict[str, dict[str, Any]]) -> None:
    """把还没读过的子代理先放进 found，列表和子代理数量不用等它们读完。mtime 留 0，表示内容还没有读。"""
    for path, _, st in todo:
        if path not in found and _is_sub(path):
            found[path] = _new_record() | {"sub": _new_brief(), "size": st.st_size}
            _read_meta(path, found[path])


def _scan_here(path: str, rec: dict[str, Any]) -> dict[str, Any] | None:
    try:
        SessionIndex._scan(path, rec)
    except OSError:
        return None
    return rec


def _scan_all(todo: list[tuple[str, dict[str, Any], os.stat_result]], workers: int) -> Iterator[tuple[str, dict[str, Any] | None, os.stat_result]]:
    """依次给出扫描结果，读不了的给出 None。workers 大于 1 时由几个进程同时扫描，给出的顺序不固定。"""
    if workers < 2:
        for path, rec, st in todo:
            yield path, _scan_here(path, rec), st
        return
    left, take, stop = iter(todo), threading.Lock(), threading.Event()
    done: queue.SimpleQueue[tuple[str, dict[str, Any] | None, os.stat_result] | None] = queue.SimpleQueue()

    def work() -> None:
        proc = _start_worker()
        try:
            while not stop.is_set():
                with take:
                    item = next(left, None)
                if item is None:
                    break
                path, rec, st = item
                fresh = None
                if proc:
                    try:
                        fresh = _ask_worker(proc, path, rec)
                    except (OSError, ValueError):
                        log.warning("扫描进程中断，改在本进程里继续", exc_info=True)
                        proc.kill()
                        proc = None
                done.put((path, fresh or _scan_here(path, rec), st))
        finally:
            done.put(None)
            if proc and proc.stdin:
                with contextlib.suppress(OSError):
                    proc.stdin.close()  # 扫描进程读到结尾就退出

    for _ in range(workers):
        threading.Thread(target=work, daemon=True).start()
    try:
        while workers:
            item = done.get()
            if item is None:
                workers -= 1
            else:
                yield item
    finally:
        stop.set()


def _start_worker() -> subprocess.Popen[bytes] | None:
    """启动一个扫描进程；启动不了时返回 None。本程序退出后管道断开，它也会退出。"""
    me = [sys.executable] if runner.FROZEN else [sys.executable, "-P", "-m", "claude_subagent_tree"]
    env = os.environ | ({"PYINSTALLER_RESET_ENVIRONMENT": "1"} if runner.FROZEN else {})
    # 不要调低优先级：电脑忙的时候会慢一倍多
    flags = subprocess.CREATE_NO_WINDOW if runner.IS_WINDOWS else 0
    try:
        return subprocess.Popen([*me, "scan"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, creationflags=flags)
    except OSError:
        log.warning("扫描进程没有启动", exc_info=True)
        return None


def _ask_worker(proc: subprocess.Popen[bytes], path: str, rec: dict[str, Any]) -> dict[str, Any] | None:
    assert proc.stdin and proc.stdout
    proc.stdin.write(json.dumps([path, rec]).encode() + b"\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    if not line.endswith(b"\n"):
        raise OSError("扫描进程没有返回结果")
    return json.loads(line)


def scan_worker() -> int:
    """扫描进程：标准输入每行是一份记录的路径和上次读到的状态，读完后在标准输出写一行结果，读不了时写 null。"""
    with contextlib.suppress(OSError):  # 主程序已经退出
        for line in sys.stdin.buffer:
            try:
                rec = _scan_here(*json.loads(line))
            except Exception:
                rec = None  # 主程序会自己再读一次，并留下错误记录
            sys.stdout.buffer.write(json.dumps(rec).encode() + b"\n")
            sys.stdout.buffer.flush()
    return 0


def _scan_line(rec: dict[str, Any], line: bytes, seen: dict[str, Any], ends: dict[str, bytes]) -> None:
    """把一行记录计入索引。ends 留下子代理最后一行往来和最后一段发言，读完后再解析。"""
    brief = rec["sub"]
    if rec["cwd"] is None and (m := _CWD.search(line)):
        rec["cwd"] = json.loads(m.group(1).decode("utf-8", errors="replace"))
    if b"-title\"" in line[:200]:
        _read_title(rec, line)
    if b'"type":"assistant"' in line and b'"usage"' in line:
        _read_usage(rec, line)
    if brief is not None and b'"type":"api-request' not in line:
        if b'"type":"assistant"' in line:
            ends["newest"] = line
            if f'"name":"{HANDBACK}"'.encode() in line:
                _read_handback(brief, line, rec["cwd"], seen)
                return
            brief["tools"] += line.count(b'"type":"tool_use"')
            if _WRITERS.search(line):
                _read_work(brief, line, seen)
            if b'"type":"text"' in line:
                ends["said"] = line
        elif b'"type":"user"' in line:
            ends["newest"] = line
            if not brief["task"]:
                _read_brief(brief, "task", line)
            if brief["open"] and b'"tool_result"' in line:
                _read_work(brief, line, seen)
    has_tool = b'"mcp__' in line and _TOOL.search(line) is not None
    has_result = bool(rec["pending"]) and b'"tool_result"' in line
    if has_tool or has_result:
        _read_calls(rec, line)
    if b"job_" in line:
        ids = {m.decode() for m in _JOB_ID.findall(line)} - rec["mentions"].keys()
        if ids and (stamps := _STAMP.findall(line)):
            for job_id in ids:
                rec["mentions"][job_id] = stamps[-1].decode()


def _handback(block: dict[str, Any]) -> str:
    args = block.get("input")
    return str(args.get("message") or "").strip() if block.get("name") == HANDBACK and isinstance(args, dict) else ""


def _read_brief(brief: dict[str, Any], key: str, line: bytes) -> None:
    """从一行记录更新子代理摘要：起止时间，以及 key 指定的文字：task 收到的任务，said 最后一段发言。"""
    try:
        entry = json.loads(line)
    except ValueError:
        return
    stamp = entry.get("timestamp")
    brief["start"] = brief["start"] or stamp
    if not key:
        brief["end"] = stamp or brief["end"]
        return
    content = (entry.get("message") or {}).get("content")
    text = _user_text(entry, content) if key == "task" else content_text(content).strip()
    if text:
        brief[key] = clip(text, 3000)


def _read_handback(brief: dict[str, Any], line: bytes, cwd: str | None, seen: dict[str, Any]) -> None:
    """记下一次交回。交回文档常由脚本写出，命令里没有写明路径，但会在交回内容里提到，所以也从这里认文件。"""
    try:
        entry = json.loads(line)
    except ValueError:
        return
    content, stamp = (entry.get("message") or {}).get("content"), entry.get("timestamp")
    text = next((_handback(b) for b in content if isinstance(b, dict) and _handback(b)), "") if isinstance(content, list) else ""
    if not text:
        return
    brief["handback"] = clip(text, 3000)
    start, end = epoch(brief["start"]), epoch(stamp)
    if start and end:
        for path in files.written_by(text, cwd, start, end, seen):
            _add_file(brief, path, CLAIMED, stamp)


def _read_work(brief: dict[str, Any], line: bytes, seen: dict[str, Any]) -> None:
    """记下子代理写过的文件：写文件工具直接给出路径；命令行则在命令结束时，看命令里提到的文件有没有在执行期间变动。"""
    try:
        entry = json.loads(line)
    except ValueError:
        return
    content, stamp = (entry.get("message") or {}).get("content"), entry.get("timestamp")
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        args = block.get("input")
        if block.get("type") == "tool_use" and isinstance(args, dict):
            target = args.get("file_path") or args.get("notebook_path")
            if block.get("name") in ("Write", "Edit", "NotebookEdit") and isinstance(target, str):
                path = os.path.normpath(os.path.join(entry.get("cwd") or "", target))
                brief["open"][str(block.get("id"))] = {"path": path, "kind": "write" if block["name"] == "Write" else "update"}
            elif block.get("name") in ("Bash", "PowerShell") and isinstance(args.get("command"), str):
                brief["open"][str(block.get("id"))] = {"at": stamp, "cwd": entry.get("cwd"), "command": args["command"][:200_000],
                                                       "later": bool(args.get("run_in_background"))}
        elif block.get("type") == "tool_result" and (began := brief["open"].pop(block.get("tool_use_id") or "", None)):
            if "path" in began:
                if not block.get("is_error"):
                    _add_file(brief, began["path"], began["kind"], stamp)
                continue
            start, end = epoch(began["at"]), epoch(stamp)
            if start and end:  # 转到后台的命令会立即返回，多留十分钟
                for path in files.written_by(began["command"], began["cwd"], start, end + (600 if began["later"] else 0), seen):
                    _add_file(brief, path, "changed", stamp)


def _add_file(brief: dict[str, Any], path: str, kind: str, stamp: str | None) -> None:
    """同一个文件每次写入都记下时间，多次交回时才能分清哪次改了它。"""
    key = os.path.normcase(path)
    if key in brief["files"] or len(brief["files"]) < 300:
        writes = brief["files"].setdefault(key, {"path": path, "writes": []})["writes"]
        if len(writes) < 100:
            writes.append([stamp, kind])


def _usage_of(line: bytes) -> tuple[str, str, list[int]] | None:
    """一行回复的 (回复编号, 日期|模型|思考强度, 用量)。

    用量依次是：回复数、没用到缓存的输入、写入缓存的输入、从缓存读取的输入、输出、输出中的思考。
    """
    entry = json.loads(line)
    message = entry.get("message") if entry.get("type") == "assistant" else None
    usage, model, at = (message.get("usage"), message.get("model"), epoch(entry.get("timestamp"))) if isinstance(message, dict) else (None, None, None)
    if not isinstance(usage, dict) or not model or model.startswith("<") or at is None:  # <synthetic> 是 Claude Code 自己写的提示，没有调用模型
        return None
    detail = usage.get("output_tokens_details") or {}
    counts = [usage.get("input_tokens"), usage.get("cache_creation_input_tokens"), usage.get("cache_read_input_tokens"), usage.get("output_tokens"), detail.get("thinking_tokens")]
    return str(message.get("id") or entry.get("uuid")), f"{date.fromtimestamp(at)}|{model}|{entry.get('effort') or ''}", [1, *(int(n or 0) for n in counts)]


def add_usage(total: dict[str, list[int]], key: str, counts: list[int], sign: int = 1) -> None:
    now = [a + sign * b for a, b in zip(total.get(key) or [0] * len(counts), counts, strict=True)]
    if any(now):
        total[key] = now
    else:
        total.pop(key, None)


def _read_usage(rec: dict[str, Any], line: bytes) -> None:
    """累计用量。一条回复按内容分成相邻的几行，每行都带着同一份用量，只能算一次，以最后一行为准。"""
    if (found := _usage_of(line)) is None:
        return
    reply, key, counts = found
    last = rec["counted"]
    if last.get("last") == reply:
        add_usage(rec["usage"], last["key"], last["counts"], -1)
    add_usage(rec["usage"], key, counts)
    rec["counted"] = {"first": last.get("first") or reply, "last": reply, "key": key, "counts": counts}


def replies_in(path: str) -> dict[str, tuple[str, list[int]]]:
    """一份记录里每条回复的用量，用来找出两份记录共有的回复。"""
    found = {}
    with open(path, "rb") as fh:
        for line in fh:
            if b'"type":"assistant"' in line and b'"usage"' in line:
                with contextlib.suppress(*MALFORMED):
                    if one := _usage_of(line):
                        found[one[0]] = one[1:]
    return found


def _read_meta(path: str, rec: dict[str, Any]) -> bool:
    """读取子代理的说明文件；内容有更新时返回 True。"""
    meta_path = path.removesuffix(".jsonl") + ".meta.json"
    try:
        mtime = os.stat(meta_path).st_mtime_ns
        if mtime == rec["meta_mtime"]:
            return False
        with open(meta_path, encoding="utf-8") as fh:
            meta = json.load(fh)
    except (OSError, ValueError):
        return False
    if not isinstance(meta, dict):
        return False
    rec["meta_mtime"] = mtime
    rec["meta"] = {k: meta.get(k) for k in ("agentType", "description", "toolUseId", "parentAgentId", "effort", "finished")}
    rec["meta"]["model"] = meta.get("pickedEffortModel") or meta.get("model")
    return True


def agent_id(path: str) -> str:
    return Path(path).stem.removeprefix("agent-")


def _read_title(rec: dict[str, Any], line: bytes) -> None:
    try:
        data = json.loads(line)
    except ValueError:
        return
    if data.get("customTitle"):
        rec["title"] = data["customTitle"]
    elif data.get("aiTitle"):
        rec["auto_title"] = data["aiTitle"]


def _read_calls(rec: dict[str, Any], line: bytes) -> None:
    try:
        entry = json.loads(line)
    except ValueError:
        return
    message = entry.get("message") if isinstance(entry, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if entry.get("type") not in ("assistant", "user") or not isinstance(content, list):
        return
    stamp = entry.get("timestamp")
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_use":
            tool = str(block.get("name") or "")
            agent = agent_of(tool)
            if not agent:
                continue
            use_id = block.get("id")
            args = block.get("input") or {}
            prompt = prompt_of(tool, args)
            rec["first"] = rec["first"] or stamp
            rec["last"] = stamp
            rec["pending"][use_id] = [tool, stamp]
            if prompt is not None and use_id not in rec["launches"]:
                rec["launches"][use_id] = {
                    "tool": tool, "agent": agent, "at": stamp, "prompt": prompt, "job_id": None, "reply": None,
                    "cwd": args.get("cwd") or entry.get("cwd"), "model": args.get("model"),
                    "effort": args.get("effort") or args.get("reasoning_effort")}
        elif block.get("type") == "tool_result" and block.get("tool_use_id") in rec["pending"]:
            use_id = block["tool_use_id"]
            rec["pending"].pop(use_id)
            rec["calls"].append(stamp)
            rec["last"] = stamp
            reply = parse_reply(content_text(block.get("content")))
            reply["at"] = stamp
            if block.get("is_error"):
                reply.update(status="failed", error=reply.get("error") or reply["final"], final="")
            launch = rec["launches"].get(use_id)
            if launch is not None:
                launch["job_id"], launch["reply"] = reply.get("job_id"), reply
            elif reply.get("job_id") and (reply["final"] or reply.get("status") not in (None, "running")):
                old = rec["replies"].get(reply["job_id"])
                if old and not reply["final"]:
                    reply["final"] = old["final"]
                rec["replies"][reply["job_id"]] = reply


@functools.cache  # 每次分组都要对全部记录算一遍
def session_of(path: str) -> tuple[str, str]:
    """会话文件对应的主会话 id 和主会话文件；子 agent 的记录归到主会话。"""
    parts = Path(path).parts
    if "subagents" in parts:
        i = parts.index("subagents")
        return parts[i - 1], str(Path(*parts[:i])) + ".jsonl"
    return Path(path).stem, path


def transcript_job(sid: str, use_id: str, launch: dict[str, Any], rec: dict[str, Any]) -> dict[str, Any]:
    """任务目录不存在时，用会话记录还原一条任务。"""
    reply = dict(launch.get("reply") or {})
    later = rec["replies"].get(launch.get("job_id") or "")
    if later:
        reply.update({k: v for k, v in later.items() if v})
    job = new_job(f"transcript/{launch['agent']}/{sid}/{use_id}", "transcript", launch["agent"],
                  launch.get("job_id") or use_id)
    status = known_status(None if reply.get("status") == "running" else reply.get("status"), reply.get("final") or "")
    job.update(kind=launch["tool"].split("__")[-1], cwd=launch.get("cwd"), created=launch["at"],
               prompt=launch["prompt"], final=reply.get("final") or "", conversation=reply.get("conversation"),
               error=reply.get("error"), files=reply.get("files") or [], status=status,
               finished=reply.get("finished") or reply.get("at"))
    set_model(job, launch.get("model"), launch.get("effort"))
    if job["final"]:
        job["items"].append({"type": "message", "text": job["final"]})
    return job


# ---------------------------------------------------------------------------
# 点开会话时读取发言
# ---------------------------------------------------------------------------


def _user_text(entry: dict[str, Any], content: Any) -> str:
    if entry.get("isMeta") or entry.get("isCompactSummary"):
        return ""
    text = _NOISE.sub("", content_text(content)).strip()
    if text.startswith(("<task-notification", "[SYSTEM NOTIFICATION", "[Request interrupted", "Caveat:", "<side-sessions-event")):
        return ""
    return text


def _said(entry: dict[str, Any]) -> Any:
    """一条用户消息的内容；不是用户消息时返回 None。Claude 忙碌时发来的消息放在 attachment 里。"""
    queued = entry.get("attachment")
    if entry.get("type") == "attachment" and isinstance(queued, dict) and queued.get("type") == "queued_command":
        return queued.get("prompt") if (queued.get("origin") or {}).get("kind") == "human" else None
    return (entry.get("message") or {}).get("content") if entry.get("type") == "user" else None


def _asked(entry: dict[str, Any], path: str, start: int) -> dict[str, Any] | None:
    """用户消息的文字，以及贴的图片各在记录的什么位置；没有可显示的内容时返回 None。"""
    content = _said(entry)
    shots = [[path, start, i] for i, b in enumerate(content) if isinstance(b, dict) and b.get("type") == "image"] if isinstance(content, list) else []
    if entry.get("isMeta") or entry.get("isCompactSummary"):
        return None
    text = _user_text(entry, content) or (ONLY_IMAGE if shots and not content_text(content).strip() else "")
    return ({"text": text} | ({"shots": shots} if shots else {})) if text else None


def pasted(path: str, start: int, index: int) -> str | None:
    """用户贴在消息里的一张图片，返回可以直接显示的 data 地址。"""
    try:
        with open(path, "rb") as fh:
            fh.seek(start)
            source = _said(json.loads(fh.readline()))[index]["source"]
        kind, data = source["media_type"], source["data"]
    except (OSError, IndexError, *MALFORMED):
        return None
    return f"data:{kind};base64,{data}" if kind in PASTED and isinstance(data, str) else None


def _delivered(entry: dict[str, Any]) -> tuple[str, str, str] | None:
    """会话收到的来自其他代理的消息，返回 (类型, 发送方编号, 正文)；不是这类消息时返回 None。

    report 是下级交回的结果，note 是其他消息：上级中途补发的，或下级、同级中途发来的；发送方为空表示直接上级。空闲时收到的记成 user，正在工作时收到的记成 attachment。
    """
    source = entry
    if entry.get("type") == "attachment":
        source = entry.get("attachment")
        if not isinstance(source, dict) or source.get("type") != "queued_command":
            return None
    elif entry.get("type") != "user":
        return None
    origin = source.get("origin")
    if not isinstance(origin, dict):
        return None
    if origin.get("kind") == "peer" and origin.get("from"):
        body, kind = str(origin.get("body") or ""), "note"
        head, found, report = body.partition("The report follows:\n")
        if origin.get("handback") or (found and head.startswith("[Subagent hand-back]")):
            kind = "report"
            if isinstance(origin.get("handbackReportText"), str):
                body = origin["handbackReportText"]
            elif found:  # 正文每行缩进了两格
                body = "\n".join(row[2:] if row.startswith("  ") else row for row in report.split("\n"))
        return (kind, str(origin["from"]), body.strip()) if body.strip() else None
    if origin.get("kind") == "coordinator":
        raw = source.get("prompt") if source is not entry else (entry.get("message") or {}).get("content")
        text = raw if isinstance(raw, str) else content_text(raw)
        text = re.sub(r"^The coordinator sent a message[^\n]*:\n", "", text.strip())
        text = re.sub(r"\n+Address this before completing your current task\.\s*$", "", text).strip()
        return ("note", "", text) if text else None
    return None


def _sent(block: dict[str, Any]) -> tuple[str, str] | None:
    """用 SendMessage 补发给其他代理的消息，返回 (对方编号, 正文)。"""
    args = block.get("input")
    if block.get("name") != "SendMessage" or not isinstance(args, dict):
        return None
    text = next((args[k] for k in ("message", "content") if isinstance(args.get(k), str) and args[k].strip()), "")
    return (str(args.get("to") or args.get("recipient") or ""), text.strip()) if text else None


class Reader:
    """一份会话记录的读取器。记录一般只在末尾追加，所以记住读到的位置，再次读取时只处理新增部分。"""

    def __init__(self, path: str) -> None:
        self.path = path
        self.lock = threading.Lock()
        self._reset()

    def _reset(self) -> None:
        self.offset, self._tail = 0, None

    def _feed(self, start: int, line: bytes) -> None:
        raise NotImplementedError

    def _advance(self) -> None:
        """处理新增的行；已读过的部分被改写时从头读。调用时要持有 lock。"""
        if not _intact(self.path, self.offset, self._tail):
            self._reset()
        for start, line in self._lines():
            try:
                self._feed(start, line)
            except MALFORMED:
                log.debug("跳过格式异常的一行：%s", self.path, exc_info=True)

    def _lines(self) -> Iterator[tuple[int, bytes]]:
        """逐行给出 (行首位置, 内容)。最后一行没有换行符时，内容完整才算读过。"""
        with open(self.path, "rb") as fh:
            fh.seek(self.offset)
            for line in fh:
                if not line.endswith(b"\n"):
                    try:
                        json.loads(line)
                    except ValueError:
                        return
                start, self.offset, self._tail = self.offset, self.offset + len(line), _tail_of(line)
                yield start, line


class EventReader(Reader):
    """读出一个会话文件里的用户消息、Claude 发言、子 agent 派发、与子代理的往来和写文件操作，按时间排列。"""

    def __init__(self, path: str, who: str = "claude") -> None:
        self.who = who
        super().__init__(path)

    def _reset(self) -> None:
        super()._reset()
        self.events: list[dict[str, Any]] = []
        self._agents: dict[str, dict[str, Any]] = {}
        self._plan = PlanTracker()

    def read(self) -> list[dict[str, Any]]:
        with self.lock:
            self._advance()
            return list(self.events)

    def _feed(self, start: int, line: bytes) -> None:
        passed, queued = _PASSED.search(line) is not None, _QUEUED.search(line) is not None and b'"type":"queued_command"' in line
        if not passed and not queued and b'"type":"assistant"' not in line and b'"type":"user"' not in line:
            return
        # 大段工具输出既不是发言也不是派发，跳过以加快读取
        if b'"tool_result"' in line[:4000] and not any(k.encode() in line for k in self._agents):
            return
        try:
            entry = json.loads(line)
        except ValueError:
            return
        if passed and (got := _delivered(entry)):
            self.events.append({"type": got[0], "at": entry.get("timestamp"), "from": got[1], "text": got[2]})
            return
        if queued and entry.get("type") == "attachment":
            if asked := _asked(entry, self.path, start):
                self.events.append({"type": "user" if self.who == "claude" else "task", "at": entry.get("timestamp"), **asked})
            return
        message = entry.get("message")
        if entry.get("type") not in ("assistant", "user") or not isinstance(message, dict):
            return
        stamp, content = entry.get("timestamp"), message.get("content")
        if entry["type"] == "user":
            results = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"] if isinstance(content, list) else []
            for block in results:
                ev = self._agents.pop(block.get("tool_use_id") or "", None)
                if ev:
                    ev["final"] = clip(content_text(block.get("content")), 20000)
                    ev["finished"] = stamp
            if not results and (asked := _asked(entry, self.path, start)):
                self.events.append({"type": "user" if self.who == "claude" else "task", "at": stamp, **asked})
            return
        for block in content if isinstance(content, list) else []:
            if block.get("type") == "text" and (block.get("text") or "").strip():
                text = block["text"].strip()
                if text != "No response requested.":
                    self.events.append({"type": self.who, "at": stamp, "text": text, "model": message.get("model")})
            elif block.get("type") == "tool_use":
                self._call(block, stamp)

    def _call(self, block: dict[str, Any], stamp: str | None) -> None:
        args = block.get("input") or {}
        step = self._plan.feed(str(block.get("name") or ""), args)
        if step is not None:
            self.events.append({"type": "plan", "at": stamp, "text": step})
        elif sent := _sent(block):
            self.events.append({"type": "followup", "at": stamp, "to": sent[0], "text": sent[1]})
        elif block.get("name") in ("Agent", "Task"):
            ev = {"type": "subagent", "at": stamp, "id": block.get("id"), "title": args.get("description") or "",
                  "text": args.get("prompt") or "", "model": args.get("model"), "final": "", "finished": None}
            ev["related"] = bool(_REVIEW_TOPIC.search(ev["title"] + ev["text"][:3000]))
            self._agents[str(block.get("id"))] = ev
            self.events.append(ev)
        elif block.get("name") in ("Write", "Edit", "NotebookEdit"):
            target = args.get("file_path") or args.get("notebook_path")
            if target:
                self.events.append({"type": "claude_file", "at": stamp, "path": target, "kind": "write" if block["name"] == "Write" else "update"})


class PlanTracker:
    """跟踪 Claude 任务清单当前进行到哪一步，用来给每一轮讨论取标题。"""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def feed(self, tool: str, args: dict[str, Any]) -> str | None:
        """返回正在进行的步骤；不是任务清单调用时返回 None。"""
        if tool == "TodoWrite":
            self.items = [dict(i) for i in args.get("todos") or [] if isinstance(i, dict)]
        elif tool.endswith("__update_plan"):
            if args.get("items"):
                self.items = [dict(i) for i in args["items"] if isinstance(i, dict)]
            for number in args.get("done") or []:
                self._set(number, "completed")
            if args.get("advance"):
                for item in self.items:
                    if item.get("status") == "in_progress":
                        item["status"] = "completed"
                nxt = next((i for i in self.items if i.get("status") == "pending"), None)
                if nxt:
                    nxt["status"] = "in_progress"
            if args.get("start"):
                self._set(args["start"], "in_progress")
        else:
            return None
        return next((str(i.get("content") or "") for i in self.items if i.get("status") == "in_progress"), "")

    def _set(self, number: Any, status: str) -> None:
        if isinstance(number, (int, float)) and 1 <= int(number) <= len(self.items):
            self.items[int(number) - 1]["status"] = status


def _tool_title(name: str, args: dict[str, Any]) -> str:
    keys = ("description", "file_path", "command", "pattern", "query", "url", "path", "notebook_path", "skill", "prompt")
    text = next((args[k] for k in keys if isinstance(args.get(k), str) and args[k]), "")
    return f"{name}  {' '.join(text.split())[:200]}".strip()


class TranscriptReader(Reader):
    """读出一个代理的完整对话：收到的任务、发言、思考、工具调用和 hook。

    工具的输入输出占了记录的大部分，界面默认又不显示，所以这里只记下它们在文件里的位置，由 step 按需读取。
    """

    def _reset(self) -> None:
        super()._reset()
        self.items: list[dict[str, Any]] = []
        self._calls: dict[str, dict[str, Any]] = {}
        self._places: dict[str, list[int]] = {}  # 调用编号 -> [调用所在的行, 结果所在的行]；hook 的是它的各行
        self._hooks: dict[tuple[str, str], str] = {}  # (触发时机, 触发它的编号) -> 最近一次 hook 的编号

    def read(self) -> list[dict[str, Any]]:
        with self.lock:
            self._advance()
            return [dict(i) for i in self.items]

    def step(self, use_id: str, limit: int) -> dict[str, Any] | None:
        """取一次工具调用的输入输出；超过 limit 时截断并标上 cut。没有这次调用时返回 None。"""
        with self.lock:
            item, places = self._calls.get(use_id), list(self._places.get(use_id, []))
        if item is None:
            return None
        texts = ["", ""]
        entries = []
        with open(self.path, "rb") as fh:
            for place in places:
                fh.seek(place)
                entries.append(json.loads(fh.readline()))
        if item["type"] == "hook":
            texts = _hook_texts(entries)
        else:
            for k, entry in enumerate(entries):
                blocks = entry["message"]["content"]
                if k == 0:
                    block = next((b for b in blocks if b.get("type") == "tool_use" and b.get("id") == use_id), {})
                    args = _args(block)
                    command = args.get("command")
                    texts[0] = command if isinstance(command, str) else json.dumps(args, ensure_ascii=False, indent=2)
                else:
                    texts[1] = content_text(next((b for b in blocks if b.get("tool_use_id") == use_id), {}).get("content"))
        return item | {"input": clip(texts[0], limit), "output": clip(texts[1], limit), "cut": any(len(x) > limit for x in texts)}

    def _done(self, use_id: str, start: int, ok: bool) -> None:
        if use_id in self._calls:
            self._calls[use_id]["ok"] = ok
            self._places[use_id] = [self._places[use_id][0], start]

    def _feed(self, start: int, line: bytes) -> None:
        passed, queued = _PASSED.search(line) is not None, _QUEUED.search(line) is not None and b'"type":"queued_command"' in line
        if not passed and not queued and _HOOK.search(line, 0, 1000):
            self._hook(start, line)
            return
        if not passed and not queued and b'"type":"assistant"' not in line and b'"type":"user"' not in line:
            return
        # 成功的工具结果只需要知道是哪一次调用，不必解析整段输出
        if not passed and b'"is_error":true' not in line and b'"type":"tool_result"' in line and (ids := _RESULT_OF.findall(line)):
            for use_id in ids:
                self._done(use_id.decode(), start, True)
            return
        try:
            entry = json.loads(line)
        except ValueError:
            return
        if passed and (got := _delivered(entry)):
            self.items.append({"type": got[0], "at": entry.get("timestamp"), "from": got[1], "text": got[2]})
            return
        if queued and entry.get("type") == "attachment":
            if asked := _asked(entry, self.path, start):
                self.items.append({"type": "task", "at": entry.get("timestamp"), **asked})
            return
        message = entry.get("message")
        if entry.get("type") not in ("assistant", "user") or not isinstance(message, dict):
            return
        at, content = entry.get("timestamp"), message.get("content")
        blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
        if entry["type"] == "user":
            results = [b for b in blocks if b.get("type") == "tool_result"]
            for block in results:
                self._done(str(block.get("tool_use_id") or ""), start, not block.get("is_error"))
            if not results and (asked := _asked(entry, self.path, start)):
                self.items.append({"type": "task", "at": at, **asked})
            return
        for block in blocks:
            kind = block.get("type")
            if kind == "text" and (block.get("text") or "").strip():
                self.items.append({"type": "message", "at": at, "text": block["text"].strip()})
            elif kind == "thinking":
                # Claude Code 大多只留下思考的签名，没有正文；空的也返回，由调用方计数
                self.items.append({"type": "reasoning", "at": at, "text": (block.get("thinking") or "").strip()})
            elif kind == "tool_use":
                if text := _handback(block):
                    self.items.append({"type": "handback", "at": at, "text": text})
                    continue
                name, args = str(block.get("name") or ""), _args(block)
                item = {"type": "tool", "at": at, "id": str(block.get("id") or ""), "name": name, "title": _tool_title(name, args), "ok": None}
                if name in ("Agent", "Task"):
                    item["prompt"] = str(args.get("prompt") or "")
                elif sent := _sent(block):
                    item["to"], item["prompt"] = sent
                target = args.get("file_path") or args.get("notebook_path")
                if name in ("Write", "Edit", "NotebookEdit") and isinstance(target, str):
                    item["file"] = {"path": target, "kind": "write" if name == "Write" else "update"}
                self._calls[item["id"]], self._places[item["id"]] = item, [start]
                self.items.append(item)


    def _hook(self, start: int, line: bytes) -> None:
        """记下一次 hook。它加进对话的内容另占一行，跟在后面，归到同一次。"""
        try:
            entry = json.loads(line)
        except ValueError:
            return
        info, use_id, ok = entry.get("attachment") or {}, str(entry.get("uuid") or start), True
        if entry.get("subtype") == "stop_hook_summary":
            commands, output = _hook_texts([entry])
            if not commands and not output:
                return  # 只有桌面端自己的内部回调
            name, ok = "Stop", not entry.get("hookErrors")
        else:
            commands, name, kind = str(info.get("command") or ""), str(info.get("hookName") or info.get("hookEvent") or "hook"), str(info.get("type"))
            event = str(info.get("hookEvent") or name)
            key = (event, str(info.get("toolUseID") or start))
            if kind == "hook_additional_context":
                last = self.items[-1] if self.items else {}
                before = self._hooks.get(key) or (last["id"] if last.get("type") == "hook" and last["name"].partition(":")[0] == event else None)
                if before:
                    self._places[before].append(start)
                    return
            self._hooks[key] = use_id
            ok = not info.get("exitCode") and not any(x in kind for x in ("error", "cancelled"))
        item = {"type": "hook", "at": entry.get("timestamp"), "id": use_id, "name": name, "title": f"{name}  {' '.join(commands.split())[:200]}".strip(),
                "ok": ok, "ms": info.get("durationMs")}
        self._calls[use_id], self._places[use_id] = item, [start]
        self.items.append(item)


def _hook_texts(entries: list[dict[str, Any]]) -> list[str]:
    """一次 hook 的 [命令, 输出]。输出依次是加进对话的内容、标准输出和错误，最后是其余说明，例如超时。"""
    commands, added, out, rest = [], [], [], {}
    known = {"type", "hookName", "hookEvent", "toolUseID", "command", "content", "stdout", "stderr", "durationMs", "hookKinds", "accountMemoryBatch"}
    for entry in entries:
        if entry.get("subtype") == "stop_hook_summary":
            commands += [str(h.get("command")) for h in entry.get("hookInfos") or [] if h.get("command") != "callback"]
            added += entry.get("hookAdditionalContext") or []
            out += [*(entry.get("hookErrors") or []), entry.get("stopReason")]
            continue
        info = entry.get("attachment") or {}
        commands += [str(info["command"])] if info.get("command") else []
        if info.get("type") == "hook_additional_context":
            content = info.get("content")
            added += content if isinstance(content, list) else [content]
            continue
        out += [info.get("stdout") or info.get("content"), info.get("stderr")]
        rest |= {k: v for k, v in info.items() if k not in known and v}
    if added:  # 标准输出是只用来带上这些内容的 JSON 时，不重复显示
        out = [x for x in out if not _only_context(x)]
    texts = [x if isinstance(x, str) else json.dumps(x, ensure_ascii=False) for x in (*added, *out) if x]
    return ["\n".join(commands), "\n\n".join(x.strip() for x in (*texts, json.dumps(rest, ensure_ascii=False, indent=2) if rest else "") if x.strip())]


def _only_context(text: Any) -> bool:
    try:
        value = json.loads(text)
    except (ValueError, TypeError):
        return False
    return isinstance(value, dict) and set(value) == {"hookSpecificOutput"} and set(value["hookSpecificOutput"] or ()) <= {"hookEventName", "additionalContext"}


def _args(block: dict[str, Any]) -> dict[str, Any]:
    args = block.get("input") or {}
    return args if isinstance(args, dict) else {"input": args}


def time_span(path: str) -> tuple[str | None, str | None]:
    """一份记录里最早和最晚的时间。只读开头和末尾，不读整个文件。"""
    try:
        with open(path, "rb") as fh:
            head = fh.read(200_000)
            fh.seek(max(0, os.path.getsize(path) - 400_000))
            tail = fh.read()
    except OSError:
        return None, None
    first, last = ([t for t in (m.decode() for m in _STAMP.findall(part)) if epoch(t)] for part in (head, tail))  # 不可能的时间不算
    return first[0] if first else None, max(last) if last else None


def first_words(path: str) -> str:
    """会话里用户说的第一句话，用来给没有标题的会话取名。只看开头的 8 MB。"""
    left = 8 << 20
    with contextlib.suppress(OSError), open(path, "rb") as fh:
        for line in fh:
            left -= len(line)
            if left < 0:
                break
            if b'"type":"user"' in line:
                with contextlib.suppress(*MALFORMED):
                    entry = json.loads(line)
                    if not _delivered(entry) and (text := _user_text(entry, entry["message"]["content"])):
                        return " ".join(text[:200].split())[:80]
    return ""


def last_reply(path: str) -> str:
    """子代理交回的完整内容；没有正式交回时取最后一段发言。"""
    try:
        items = TranscriptReader(path).read()
    except OSError:
        return ""
    for kind in ("handback", "message"):
        text = next((i["text"] for i in reversed(items) if i["type"] == kind), "")
        if text:
            return text
    return ""
