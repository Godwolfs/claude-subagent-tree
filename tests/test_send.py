import random
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from conftest import FAKE, codex_events

from claude_subagent_tree import agents, runner
from claude_subagent_tree.core import Core
from claude_subagent_tree.sessions import SessionIndex


@pytest.fixture
def core(home):
    core = Core(index=SessionIndex())
    core.refresh()
    return core


def wait(core, disc, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        core.refresh(scan=False)
        replies = [e for e in core.timeline(disc)["entries"] if e["type"] == "reply"]
        if replies and all(e["job"]["status"] != "running" for e in replies):
            return replies
        time.sleep(0.1)
    raise AssertionError("任务没有按时结束")


def test_send_to_both_then_continue(core, home):
    text = '第一行 "引号" %PATH%\n第二行 & <尖括号>'
    sent = core.send({"targets": ["codex", "agy"], "prompt": text}, home / "ws")
    assert sent["errors"] == [] and sent["discussion"].startswith("chat:")
    replies = {e["job"]["agent"]: e for e in wait(core, sent["discussion"])}
    assert replies["codex"]["text"] == "收到：" + text
    assert replies["agy"]["text"] == "收到：" + text + agents.READ_ONLY_NOTE
    assert core.timeline(sent["discussion"])["entries"][0]["text"] == text  # 界面显示用户原话，不带附加说明
    core.send({"targets": ["agy"], "prompt": "继续", "discussion": sent["discussion"]}, home / "ws")
    last = wait(core, sent["discussion"])[-1]
    assert (last["job"]["conversation"], last["job"]["round"]) == ("conv-new", 2)
    core.send({"targets": ["agy"], "prompt": "另起", "discussion": sent["discussion"], "conversation": "new"}, home / "ws")
    wait(core, sent["discussion"])
    assert len(core.overview()["discussions"]) == 1


def test_busy_and_cancel(core, home):
    sent = core.send({"targets": ["codex"], "prompt": "慢"}, home / "ws")
    disc = sent["discussion"]
    end = time.monotonic() + 15
    while time.monotonic() < end and not core.timeline(disc)["entries"][0]["job"]["conversation"]:
        time.sleep(0.1)
        core.refresh(scan=False)
    again = core.send({"targets": ["codex"], "prompt": "再问", "discussion": disc}, home / "ws")
    assert again["errors"] == [{"agent": "codex", "code": "busy"}]
    assert core.cancel(core.discussions[disc]["jobs"][0]) == {"ok": True}
    assert wait(core, disc)[0]["job"]["status"] == "cancelled"


def test_cannot_cancel_jobs_started_elsewhere(core, make_job):
    make_job("codex", "job_x", codex_events("进行中"), finished=None)
    core.refresh()
    assert core.cancel("codex-cli-mcp/codex/job_x") == {"ok": False}


def test_missing_cli_and_bad_folder(core, home, monkeypatch):
    assert core.send({"targets": ["agy"], "prompt": "x", "cwd": str(home / "none")}, home)["errors"][0]["code"] == "cwd"
    monkeypatch.delenv("AGY_BIN")
    monkeypatch.setenv("PATH", "")
    assert core.send({"targets": ["agy"], "prompt": "x", "cwd": str(home)}, home)["errors"][0]["code"] == "no_agy"
    assert agents.models("agy") == {"installed": False, "models": []}


def test_models(home):
    assert agents.models("codex")["models"] == [{"id": "gpt-a", "name": "GPT A"}]
    assert agents.models("agy")["models"] == [{"id": "gem-a", "name": "Gemini A"}]


def test_permission_arguments(tmp_path):
    new = agents.codex_args(tmp_path, conversation=None, cwd="C:\\w", write=False, model="m")
    assert new[new.index("-s") + 1] == "read-only" and new[-1] == "-"
    old = agents.codex_args(tmp_path, conversation="t1", cwd="C:\\w", write=True, model=None)
    assert old[:2] == ["exec", "resume"] and 'sandbox_mode="workspace-write"' in old and "-C" not in old and old[-2:] == ["t1", "-"]
    assert "--dangerously-skip-permissions" not in agents.agy_args(tmp_path, "x", conversation=None, write=False, model=None)
    assert "--dangerously-skip-permissions" in agents.agy_args(tmp_path, "x", conversation=None, write=True, model=None)


def test_long_prompt_goes_through_file(tmp_path):
    text = "长" * (agents.MAX_INLINE_PROMPT + 1)
    args = agents.agy_args(tmp_path, text, conversation=None, write=False, model=None)
    assert len(args[0]) < 1000 and f"--add-dir={tmp_path}" in args
    assert (tmp_path / "prompt.md").read_text(encoding="utf-8") == text


def prepared(home, argv=None):
    job = runner.prepare_job(home / "jobs", "exec", {})
    return job, argv or [sys.executable, "-c", "print('已执行')"]


def test_job_never_runs_after_start_timeout(home, monkeypatch):
    job, argv = prepared(home)
    monkeypatch.setattr(runner, "START_TIMEOUT", 0.2)
    with monkeypatch.context() as m:
        m.setattr(runner.subprocess, "Popen", lambda *a, **k: SimpleNamespace(poll=lambda: None))  # 运行进程迟迟没有开始
        with pytest.raises(runner.StartError):
            runner.start_job(job, argv, cwd=str(home), stdin_text="", done_markers=[])
    assert runner.run_job(job) == 1  # 界面报告失败之后它才开始
    assert not (job / "stdout.txt").exists() and not (job / "runner.json").exists()


def test_start_right_at_the_timeout_is_never_ambiguous(home, monkeypatch):
    """报告失败与实际执行必须正好二选一，不论运行进程在哪一刻开始。"""
    real, outcomes = subprocess.Popen, set()
    monkeypatch.setattr(runner, "START_TIMEOUT", 0.15)
    for i in range(24):
        job, argv = prepared(home)
        delay, late = 0.05 + i % 12 * 0.02 + random.random() * 0.01, []

        def popen(command, *args, late=late, job=job, delay=delay, **kwargs):
            if "run-job" not in command:
                return real(command, *args, **kwargs)
            late.append(threading.Timer(delay, runner.run_job, [job]))
            late[0].start()
            return SimpleNamespace(poll=lambda: None)

        monkeypatch.setattr(runner.subprocess, "Popen", popen)
        try:
            runner.start_job(job, argv, cwd=str(home), stdin_text="", done_markers=[])
            started = True
        except runner.StartError:
            started = False
        late[0].join(20)
        assert started == (job / "stdout.txt").exists() == (job / "exit.json").exists()
        outcomes.add(started)
    assert outcomes == {True, False}


def test_runner_that_dies_early_is_reported_at_once(home, monkeypatch):
    job, argv = prepared(home)
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *a, **k: SimpleNamespace(poll=lambda: 1))
    begin = time.monotonic()
    with pytest.raises(runner.StartError):
        runner.start_job(job, argv, cwd=str(home), stdin_text="", done_markers=[])
    assert time.monotonic() - begin < 5


def test_cancel_before_the_job_starts(home):
    job, argv = prepared(home)
    runner.write_json(job / "meta.json", {**runner.read_json(job / "meta.json"), "argv": argv})
    (job / "stdin.txt").write_text("", encoding="utf-8")
    assert runner.cancel_job(job) is True
    assert runner.run_job(job) == 1 and not (job / "stdout.txt").exists()
    assert runner.read_json(job / "exit.json")["cancelled"] is True


@pytest.mark.parametrize("where", ["prepare_job", "start_job"])
def test_one_side_fails_the_other_continues(core, home, monkeypatch, where):
    real = getattr(runner, where)

    def broken(path, *args, **kwargs):
        if "agy" in str(path):
            raise OSError(28, "磁盘已满")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(runner, where, broken)
    sent = core.send({"targets": ["codex", "agy"], "prompt": "你好"}, home / "ws")
    assert sent["errors"] == [{"agent": "agy", "code": "record"}]
    replies = {e["job"]["agent"]: e for e in wait(core, sent["discussion"])}
    assert replies["codex"]["text"] == "收到：你好"
    assert "agy" not in replies or replies["agy"]["job"]["status"] == "failed"


def test_failure_that_cannot_be_recorded_leaves_nothing_running(core, home, monkeypatch):
    monkeypatch.setattr(runner, "start_job", lambda *a, **k: (_ for _ in ()).throw(OSError(28, "磁盘已满")))
    real = runner.write_json
    monkeypatch.setattr(runner, "write_json", lambda p, d: real(p, d) if p.name == "meta.json" else (_ for _ in ()).throw(OSError(28, "磁盘已满")))
    assert core.send({"targets": ["codex"], "prompt": "x"}, home / "ws")["errors"] == [{"agent": "codex", "code": "record"}]
    assert list((home / "codex" / "jobs").iterdir()) == []


def test_prompt_the_system_cannot_pass_on(core, home):
    sent = core.send({"targets": ["agy"], "prompt": "前\0后"}, home / "ws")
    reply = wait(core, sent["discussion"])[0]["job"]
    assert reply["status"] == "failed" and "无法启动" in reply["error"]


@pytest.mark.parametrize("name", ["agy.cmd", "agy.BAT", "agy.cmd ", "agy.ps1"])
def test_script_wrappers_are_refused(core, home, monkeypatch, name):
    (home / name.strip()).write_text("@echo off", encoding="utf-8")
    monkeypatch.setenv("AGY_BIN", str(home / name.strip()) + name[len(name.rstrip()):])
    monkeypatch.setenv("CODEX_BIN", str(home / name.strip()))
    assert core.send({"targets": ["codex", "agy"], "prompt": 'a" & b'}, home / "ws") == {
        "discussion": None, "errors": [{"agent": "codex", "code": "wrapper"}, {"agent": "agy", "code": "wrapper"}]}


def test_wrapper_found_on_path(home, monkeypatch):
    folder = home / "npm"
    folder.mkdir()
    for name in ("codex.cmd", "agy.cmd"):
        (folder / name).write_text("@echo off", encoding="utf-8")
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.delenv("CODEX_BIN")
    monkeypatch.delenv("AGY_BIN")
    for base in (agents.codex_base, agents.agy_base):
        with pytest.raises(agents.LaunchError, match="wrapper"):
            base()
    # npm 的标准安装：绕过 .cmd，直接用 node 运行 codex.js
    script = folder / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
    script.parent.mkdir(parents=True)
    script.write_text("", encoding="utf-8")
    (folder / "node.exe").write_bytes(b"")
    assert agents.codex_base() == [str(folder / "node.exe"), str(script)]
    monkeypatch.setenv("CODEX_BIN", str(folder / "codex.cmd"))
    assert agents.codex_base() == [str(folder / "node.exe"), str(script)]


def test_model_query_timeout_stops_the_whole_tree(home):
    code = "import subprocess, sys; subprocess.run([sys.executable, '-c', 'import time; time.sleep(40)'])"
    begin = time.monotonic()
    assert agents._run([sys.executable, "-c", code], timeout=1) == ""
    assert time.monotonic() - begin < 15
    assert agents._run([sys.executable, str(FAKE), "models"]).startswith("gem-a")


def test_cancel_reports_a_process_it_cannot_confirm(core, home, monkeypatch):
    """无法确认进程属于这个任务时，界面要得到说明，任务仍显示进行中。"""
    disc = core.send({"targets": ["codex"], "prompt": "慢"}, home / "ws")["discussion"]
    key = core.discussions[disc]["jobs"][0]
    with monkeypatch.context() as patch:
        patch.setattr("claude_subagent_tree.runner.cancel_job", lambda d: False)
        assert core.cancel(key) == {"ok": False, "code": "unsure"}
    assert core.jobs[key]["status"] == "running"
    assert core.cancel(key) == {"ok": True}
