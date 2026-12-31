"""在独立进程里运行 codex / agy，并把结果写进任务目录。

取自作者的 codex-cli-mcp 和 agy-cli-mcp（MIT），目录格式与它们一致，所以 APP 里发起的对话和
Claude 通过 MCP 发起的对话可以用同一种方式读取。APP 关闭后任务继续运行。

任务目录：
    meta.json    创建任务时写入
    stdin.txt    送给子进程标准输入的内容
    runner.json  运行进程和子进程的编号、开始时间
    stdout.txt / stderr.txt
    exit.json    退出码和结束时间
    cancel.flag  用户要求停止时创建
    claim        决定执行还是放弃时创建，先创建的一方说了算

本文件会被当作脚本单独运行，不能导入包内其他模块。
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

IS_WINDOWS = os.name == "nt"
FROZEN = bool(getattr(sys, "frozen", False))
START_TIMEOUT = 30.0  # 首次运行打包后的程序时，杀毒软件扫描可能要十几秒
_LATE, _EARLY = 2.0, 300.0  # 进程创建时间与 started_at 允许的差距：started_at 可能只精确到秒，而且在进程启动之后才写下


class StartError(OSError):
    """运行进程没有启动，并且可以确定任务没有执行、之后也不会执行。"""


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")  # 精确到毫秒，同一秒内的任务才能排对先后


def epoch(stamp: Any) -> float | None:
    if not isinstance(stamp, str) or not stamp:
        return None
    try:
        at = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except (ValueError, OSError, OverflowError):
        return None
    return at if 86400 <= at < 32503680000 else None  # 1970 年以前和 3000 年以后的，Windows 换算不成本地日期，当作没有时间


def read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    for left in range(20, -1, -1):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # 别的线程或杀毒软件正在读这个文件，稍等再试
            if not left:
                raise
            time.sleep(0.05)


def _created(handle: Any) -> float | None:
    """进程的创建时间；取不到时返回 None。"""
    times = [ctypes.c_ulonglong() for _ in range(4)]
    if not ctypes.windll.kernel32.GetProcessTimes(handle, *map(ctypes.byref, times)) or not times[0].value:
        return None
    return times[0].value / 1e7 - 11644473600  # 从 1601 年起、以 100 纳秒为单位


def process_state(pid: Any, started: float | None, *, early: float = _EARLY, kill: bool = False) -> str:
    """编号对应的进程现在是什么情况。系统会把已退出进程的编号分给别的程序，所以要核对创建时间。

    started 是任务记录里的开始时间。kill 为真时，确认是任务自己的进程才结束它和它的子进程。
    返回 gone（已退出）、ours（任务自己的）、other（编号已归别的程序）或 unknown（在运行，但无法确认）。
    """
    if not isinstance(pid, int) or not 0 < pid < 2**32:
        return "gone"
    if not IS_WINDOWS:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return "gone"
        except (OSError, OverflowError):
            pass
        return "unknown"
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = ctypes.c_void_p
    raw = kernel32.OpenProcess(0x1000, False, ctypes.c_ulong(pid))
    if not raw:
        return "gone"
    handle = ctypes.c_void_p(raw)
    try:
        code = ctypes.c_ulong()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:
            return "gone"
        created = _created(handle)
        if created is None or started is None:
            return "unknown"
        if not started - early <= created <= started + _LATE:
            return "other"
        if kill:
            kill_tree(pid)  # 句柄还开着，这期间编号不会被分给别的进程
        return "ours"
    finally:
        kernel32.CloseHandle(handle)


def kill_tree(pid: Any) -> None:
    """结束进程和它的子进程。调用方要确保编号仍属于自己的进程；不确定时用 process_state 的 kill 参数。"""
    if not isinstance(pid, int) or pid <= 0:
        return
    if IS_WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW, check=False)
        return
    import signal

    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except OSError:
        pass


def _group_kwargs() -> dict[str, Any]:
    if not IS_WINDOWS:
        return {"start_new_session": True}
    # 不能再加 DETACHED_PROCESS：它会让 CREATE_NO_WINDOW 失效，下一层进程就会弹出黑色的控制台窗口
    return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}


def prepare_job(root: Path, kind: str, extra: dict[str, Any]) -> Path:
    job_id = f"job_{datetime.now().strftime('%Y%m%d-%H%M%S')}_{uuid.uuid4().hex[:6]}"
    d = root / job_id
    d.mkdir(parents=True)
    try:
        write_json(d / "meta.json", {"job_id": job_id, "kind": kind, "created_at": now_iso(), **extra})
    except (OSError, ValueError):
        shutil.rmtree(d, ignore_errors=True)  # 刚建的空目录，不留下
        raise
    return d


def claim(d: Path) -> bool:
    """决定任务是执行还是放弃：谁先建出 claim 文件谁说了算，避免一方已报告失败、另一方仍然执行。"""
    try:
        (d / "claim").touch(exist_ok=False)
    except FileExistsError:
        return False
    return True


def start_job(d: Path, argv: list[str], *, cwd: str, stdin_text: str, done_markers: list[str]) -> None:
    """启动运行进程，等它开始执行。抛出异常时，任务一定没有执行，之后也不会执行。"""
    meta = read_json(d / "meta.json")
    meta.update(argv=argv, cwd=cwd, timeout_sec=0, done_markers=done_markers, done_grace_sec=10.0)
    write_json(d / "meta.json", meta)
    (d / "stdin.txt").write_text(stdin_text, encoding="utf-8")
    me = [sys.executable] if FROZEN else [sys.executable, str(Path(__file__).resolve())]
    env = os.environ.copy()
    if FROZEN:
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"  # 让打包后的程序把自己当作全新实例启动
    try:
        proc = subprocess.Popen([*me, "run-job", str(d)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, cwd=str(d), close_fds=True, env=env, **_group_kwargs())
    except OSError as exc:
        raise StartError(f"无法启动运行进程：{exc}") from exc
    deadline = time.monotonic() + START_TIMEOUT
    while True:
        exited = proc.poll() is not None  # 先看进程再看文件，否则会漏掉刚写完就退出的情况
        if (d / "runner.json").exists() or (d / "exit.json").exists():
            return
        if exited:
            raise StartError("运行进程没有开始执行就退出了")
        # 超时后先抢 claim：抢到了，运行进程就不会再执行；没抢到说明它刚好已经开始，继续等它写下编号
        if time.monotonic() > deadline and claim(d):
            raise StartError(f"运行进程在 {START_TIMEOUT:.0f} 秒内没有启动")
        time.sleep(0.05)


def cancel_job(d: Path) -> bool:
    """停止任务。进程在运行、但无法确认它属于这个任务时不结束它，返回 False。"""
    info = read_json(d / "runner.json")
    pids, started = ("child_pid", "runner_pid"), epoch(info.get("started_at"))
    if any(process_state(info.get(k), started) == "unknown" for k in pids):
        return False
    (d / "cancel.flag").write_text(now_iso(), encoding="utf-8")
    if not (d / "runner.json").exists() and not claim(d):
        # 已经开始执行，但还没写下进程编号
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not (d / "runner.json").exists() and not (d / "exit.json").exists():
            time.sleep(0.05)
    info = read_json(d / "runner.json")
    for key in pids:
        process_state(info.get(key), epoch(info.get("started_at")), kill=True)
    time.sleep(0.3)
    if not (d / "exit.json").exists():
        write_json(d / "exit.json", {"exit_code": None, "finished_at": now_iso(), "cancelled": True})
    return True


def run_job(d: Path) -> int:
    meta = read_json(d / "meta.json")
    argv = meta["argv"]
    markers = [m.encode() for m in meta.get("done_markers") or []]
    grace = float(meta.get("done_grace_sec") or 10)
    if not claim(d) or (d / "cancel.flag").exists() or (d / "exit.json").exists():
        return 1  # 启动方已经放弃，或用户已经停止
    if FROZEN and IS_WINDOWS:
        ctypes.windll.kernel32.SetDllDirectoryW(None)  # 避免 codex / agy 加载到本程序自带的 DLL
    stdout_path = d / "stdout.txt"
    with (d / "stdin.txt").open("rb") as fin, stdout_path.open("wb") as fout, (d / "stderr.txt").open("wb") as ferr:
        try:
            child = subprocess.Popen(argv, cwd=meta.get("cwd") or None, stdin=fin, stdout=fout, stderr=ferr, **_group_kwargs())
        except (OSError, ValueError) as exc:
            write_json(d / "runner.json", {"runner_pid": os.getpid(), "child_pid": None, "started_at": now_iso()})
            write_json(d / "exit.json", {"exit_code": None, "finished_at": now_iso(), "start_error": f"无法启动 {argv[0]!r}：{exc}"})
            return 1
        try:
            write_json(d / "runner.json", {"runner_pid": os.getpid(), "child_pid": child.pid, "started_at": now_iso()})
        except OSError:
            kill_tree(child.pid)  # 没有留下编号，启动方会报告失败，所以不能让它继续运行
            raise
        if (d / "cancel.flag").exists():
            kill_tree(child.pid)  # 用户在写下编号之前就要求停止
        done_at: float | None = None
        stopped = False
        pos, tail = 0, b""
        while True:
            try:
                code = child.wait(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                pass
            if done_at is None:
                with stdout_path.open("rb") as fh:
                    fh.seek(pos)
                    chunk = fh.read()
                pos += len(chunk)
                window = tail + chunk
                if any(m in window for m in markers):
                    done_at = time.monotonic()
                tail = window[-4096:]
            elif time.monotonic() - done_at > grace:
                # 命令行工具有时输出完结果却不退出，等一会儿再结束它
                stopped, code = True, 0
                kill_tree(child.pid)
                child.wait()
                break
    if not (d / "exit.json").exists():
        write_json(d / "exit.json", {"exit_code": code, "finished_at": now_iso(), "timed_out": False, "stopped_after_done": stopped})
    return 0


if __name__ == "__main__":
    sys.exit(run_job(Path(sys.argv[2])) if len(sys.argv) == 3 and sys.argv[1] == "run-job" else 2)
