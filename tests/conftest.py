"""测试用的合成数据：不读取本机真实记录，也不调用真实的 codex / agy。"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

FAKE = Path(__file__).parent / "fake_cli.py"


@pytest.fixture
def home(tmp_path, monkeypatch):
    for name, value in {"USERPROFILE": tmp_path, "HOME": tmp_path, "CODEX_CLI_MCP_HOME": tmp_path / "codex",
                        "AGY_CLI_MCP_HOME": tmp_path / "agy", "CLAUDE_CONFIG_DIR": tmp_path / "claude", "CODEX_HOME": tmp_path / "codex-home",
                        "CODEX_BIN": FAKE, "AGY_BIN": FAKE}.items():
        monkeypatch.setenv(name, str(value))
    return tmp_path


@pytest.fixture
def make_job(home):
    def make(agent, job_id, events, *, prompt="问题", created="2026-01-01T00:00:00+00:00", finished="2026-01-01T00:01:00+00:00",
             exit_code=0, argv=None, last=None, **meta):
        d = home / agent / "jobs" / job_id
        d.mkdir(parents=True)
        argv = argv or (["codex", "exec", "-"] if agent == "codex" else ["agy", f"--print={prompt}"])
        write(d / "meta.json", {"job_id": job_id, "kind": "exec", "created_at": created, "argv": argv, "cwd": str(home), **meta})
        (d / "stdin.txt").write_text(prompt if agent == "codex" else "", encoding="utf-8")
        (d / "stdout.txt").write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events), encoding="utf-8")
        if finished:
            write(d / "runner.json", {"runner_pid": 0, "child_pid": 0})
            write(d / "exit.json", {"exit_code": exit_code, "finished_at": finished})
        else:
            write(d / "runner.json", {"runner_pid": os.getpid(), "child_pid": 0})
        if last:
            (d / "last_message.txt").write_text(last, encoding="utf-8")
        return d

    return make


@pytest.fixture
def sleeper():
    """一个与任务无关、由测试自己启动的进程。"""
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], creationflags=subprocess.CREATE_NO_WINDOW)
    yield proc
    proc.kill()
    proc.wait()


def write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def codex_events(text, thread="thread-1", *extra):
    return [{"type": "thread.started", "thread_id": thread}, *extra,
            {"type": "item.completed", "item": {"type": "agent_message", "text": text}},
            {"type": "turn.completed", "usage": {"input_tokens": 5, "output_tokens": 2}}]


def agy_events(text, conversation="conv-1", *extra):
    return [{"event": "init", "conversation_id": conversation, "init": {"model": "gemini-test"}}, *extra,
            {"event": "step_update", "step_update": {"step_index": 9, "step_type": "agent_response", "text_delta": text}},
            {"event": "result", "result": {"conversation_id": conversation, "status": "SUCCESS", "response": text}}]
