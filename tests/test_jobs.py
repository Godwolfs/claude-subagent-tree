import copy
import json
import os

import pytest
from conftest import agy_events, codex_events, write

from claude_subagent_tree import runner
from claude_subagent_tree.jobs import JobStore, summary


def load(key):
    return JobStore().refresh()[key]


def test_codex_job(make_job, home):
    change = {"type": "item.completed", "item": {"type": "file_change", "changes": [{"path": "out/a.md", "kind": "add"}]}}
    cmd = {"type": "item.completed", "item": {"type": "command_execution", "command": "dir", "aggregated_output": "x", "exit_code": 1}}
    make_job("codex", "job_a", codex_events("过程", "t1", change, cmd), prompt="看看", last="结论",
             argv=["codex", "exec", "-m", "gpt-x", "-"])
    job = load("codex-cli-mcp/codex/job_a")
    assert (job["status"], job["prompt"], job["final"], job["conversation"], job["model"]) == ("completed", "看看", "结论", "t1", "gpt-x")
    assert job["files"] == [{"path": str(home / "out" / "a.md"), "kind": "add"}]
    assert [i["type"] for i in job["items"]] == ["file", "command", "message"]
    assert job["items"][1]["ok"] is False


def test_codex_failure_shows_reason(make_job):
    make_job("codex", "job_f", [{"type": "error", "message": "Reconnecting... 1/5"},
                                {"type": "turn.failed", "error": {"message": "额度用完"}}], exit_code=1)
    job = load("codex-cli-mcp/codex/job_f")
    assert (job["status"], job["error"]) == ("failed", "额度用完")


def test_agy_job(make_job, home):
    target = str(home / "b.md")
    tool = {"event": "step_update", "step_update": {"step_index": 1, "tool_name": "write_file", "state": "DONE",
                                                   "tool_info": {"parameters": {"Path": target}}}}
    make_job("agy", "job_b", agy_events("好的", "c1", tool), prompt="第一行\n第二行")
    job = load("agy-cli-mcp/agy/job_b")
    assert (job["prompt"], job["final"], job["conversation"], job["model"]) == ("第一行\n第二行", "好的", "c1", "gemini-test")
    assert job["files"] == [{"path": target, "kind": "write"}]


def test_running_and_lost(make_job, home):
    make_job("codex", "job_run", codex_events("部分"), finished=None)
    d = make_job("codex", "job_lost", [], finished=None)
    (d / "runner.json").write_text(json.dumps({"runner_pid": 0}), encoding="utf-8")
    jobs = JobStore().refresh()
    assert jobs["codex-cli-mcp/codex/job_run"]["status"] == "running"
    assert jobs["codex-cli-mcp/codex/job_lost"]["status"] == "lost"


def test_legacy_agy_and_damaged_record(home):
    d = home / ".agy-mcp" / "sessions" / "job_old"
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"status": "completed", "session_id": "s", "request": {"prompt": "旧问题"}}), encoding="utf-8")
    (d / "events.jsonl").write_text('{"type":"assistant","text":"旧回答"}\n坏行\n', encoding="utf-8")
    bad = home / "agy" / "jobs" / "job_bad"
    bad.mkdir(parents=True)
    (bad / "meta.json").write_text('{"argv": 5}', encoding="utf-8")
    jobs = JobStore().refresh()
    assert jobs["agy-mcp/agy/job_old"]["final"] == "旧回答"
    assert "无法识别" in jobs["agy-cli-mcp/agy/job_bad"]["error"]


def test_cache_picks_up_new_output(make_job):
    d = make_job("codex", "job_c", codex_events("一"))
    store = JobStore()
    first = store.refresh()["codex-cli-mcp/codex/job_c"]
    assert store.refresh()["codex-cli-mcp/codex/job_c"] is first
    (d / "last_message.txt").write_text("更新后的结论", encoding="utf-8")
    assert store.refresh()["codex-cli-mcp/codex/job_c"]["final"] == "更新后的结论"


def test_reused_process_number_counts_as_lost(make_job, sleeper):
    d = make_job("codex", "job_r", codex_events("部分"), finished=None)
    now = runner.now_iso()
    for started, status in ((now, "running"), ("2020-01-01T00:00:00+00:00", "lost"), ("2099-01-01T00:00:00+00:00", "lost"),
                            (None, "running"), (5, "running"), ("乱写", "running")):
        write(d / "runner.json", {"runner_pid": sleeper.pid, "child_pid": None, "started_at": started})
        assert load("codex-cli-mcp/codex/job_r")["status"] == status, started


def test_cancel_only_stops_its_own_process(make_job, sleeper):
    now = runner.now_iso()
    other = make_job("codex", "job_o", [], finished=None)
    write(other / "runner.json", {"runner_pid": sleeper.pid, "child_pid": sleeper.pid, "started_at": "2020-01-01T00:00:00+00:00"})
    assert runner.cancel_job(other) is True  # 任务早就不在了，标为已停止即可
    assert load("codex-cli-mcp/codex/job_o")["status"] == "cancelled" and sleeper.poll() is None

    unknown = make_job("codex", "job_u", [], finished=None)
    write(unknown / "runner.json", {"runner_pid": sleeper.pid})
    assert runner.cancel_job(unknown) is False
    assert load("codex-cli-mcp/codex/job_u")["status"] == "running" and sleeper.poll() is None

    mine = make_job("codex", "job_m", [], finished=None)
    write(mine / "runner.json", {"runner_pid": None, "child_pid": sleeper.pid, "started_at": now})
    assert runner.cancel_job(mine) is True
    assert sleeper.wait(10) != 0 and load("codex-cli-mcp/codex/job_m")["status"] == "cancelled"


def test_process_state_ignores_bad_numbers():
    assert {runner.process_state(pid, None) for pid in (None, "12", 0, -1, 2**32, 2**70, 1.5, [1])} == {"gone"}
    assert runner.process_state(os.getpid(), None) == "unknown"


def leaves(node, path=()):
    """嵌套数据里每个位置的路径。"""
    if path:
        yield path
    for key, value in node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ():
        yield from leaves(value, (*path, key))


def replaced(data, path, value):
    data = copy.deepcopy(data)
    node = data
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return data


WRONG = [None, 5, True, "文字", [], ["a", 1], [{"x": 1}], {}, {"x": [1]}]
CODEX = codex_events("好", "t", {"type": "error", "message": "a", "error": {"message": "b"}}, *[
    {"type": "item.completed", "item": item} for item in (
        {"type": "reasoning", "text": "想"}, {"type": "command_execution", "command": "c", "aggregated_output": "o", "exit_code": 0},
        {"type": "file_change", "status": "completed", "changes": [{"path": "a.md", "kind": "add"}]},
        {"type": "mcp_tool_call", "server": "s", "tool": "t", "arguments": {"a": 1}, "result": {"b": 2}, "status": "completed"},
        {"type": "web_search", "query": "q"}, {"type": "error", "message": "m"})])
AGY = agy_events("好", "c", {"event": "error", "error": {"message": "x"}}, *[{"event": "step_update", "step_update": step} for step in (
    {"step_index": 1, "tool_name": "write_file", "state": "DONE", "tool_info": {"parameters": {"Path": "a.md"}, "output": "o"}},
    {"step_index": 2, "tool_name": "run", "state": "ERROR", "tool_info": {"parameters": {"CommandLine": "c"}, "error": {"message": "e"}}},
    {"step_index": 3, "tool_name": "sub", "subagent_info": {"subagents": [{"role": "r", "initial_prompt": "p"}]}})])


def usable(job):
    """界面和分组依赖的字段都是约定的类型。"""
    summary(job)
    json.dumps(job, ensure_ascii=False)
    texts = ("id", "status", "prompt", "final")
    maybe = ("kind", "cwd", "created", "finished", "model", "conversation", "error", "viewer")
    return (all(isinstance(job[k], str) for k in texts) and all(job[k] is None or isinstance(job[k], str) for k in maybe)
            and all(isinstance(f["path"], str) for f in job["files"])
            and all(isinstance(i.get(k, ""), str) for i in job["items"] for k in ("text", "title", "input", "output"))
            and all(isinstance(i["path"], str) for i in job["items"] if i["type"] == "file"))


@pytest.mark.parametrize("agent,events", [("codex", CODEX), ("agy", AGY)])
def test_wrong_types_in_events(make_job, agent, events):
    d = make_job(agent, "job_w", events)
    for path in leaves(events):
        for value in WRONG:
            lines = [json.dumps(e, ensure_ascii=False) for e in replaced(events, path, value)]
            (d / "stdout.txt").write_text("\n".join(lines), encoding="utf-8")
            job = load(f"{agent}-cli-mcp/{agent}/job_w")
            assert usable(job) and "无法识别" not in (job["error"] or ""), (path, value)


@pytest.mark.parametrize("name,data", [
    ("meta.json", {"job_id": "j", "kind": "exec", "created_at": "2026-01-01T00:00:00+00:00", "cwd": "C:\\w", "session_ref": "s", "prompt_preview": "p",
                   "viewer": {"discussion": "chat:1", "prompt": "问"}}),
    ("runner.json", {"runner_pid": 1, "child_pid": 1, "started_at": "2026-01-01T00:00:00+00:00"}),
    ("exit.json", {"exit_code": 0, "finished_at": "2026-01-01T00:01:00+00:00", "start_error": "e", "timed_out": False, "cancelled": False})])
def test_wrong_types_in_records(make_job, name, data):
    d = make_job("codex", "job_w", codex_events("好"), finished=None if name == "runner.json" else "2026-01-01T00:01:00+00:00")
    for path in leaves(data):
        for value in WRONG:
            write(d / name, replaced(data, path, value))
            job = load("codex-cli-mcp/codex/job_w")
            assert usable(job) and "无法识别" not in (job["error"] or ""), (path, value)


def test_wrong_types_in_legacy_records(home):
    d = home / ".agy-mcp" / "sessions" / "job_old"
    data = {"job_id": "j", "status": "running", "pid": 1, "cwd": "C:\\w", "started_at": "2026-01-01T00:00:00+00:00", "updated_at": "2026-01-01T00:00:00+00:00",
            "session_id": "s", "error": "e", "artifacts": [{"path": "a.md"}], "request": {"mode": "m", "prompt": "p", "model": "g", "session_id": "s"}}
    for path in leaves(data):
        for value in WRONG:
            write(d / "meta.json", replaced(data, path, value))
            job = load("agy-mcp/agy/job_old")
            assert usable(job) and "无法识别" not in (job["error"] or ""), (path, value)
