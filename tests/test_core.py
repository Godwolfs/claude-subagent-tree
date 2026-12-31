import json
import os

import pytest
from conftest import agy_events, codex_events

from claude_subagent_tree.core import Core
from claude_subagent_tree.sessions import SessionIndex


def line(kind, at, content, **extra):
    return json.dumps({"type": kind, "timestamp": f"2026-01-01T00:{at}Z", "cwd": "C:\\work", "message": {"content": content, "model": "claude-x"}, **extra},
                      ensure_ascii=False, separators=(",", ":"))


def use(uid, name, args):
    return [{"type": "tool_use", "id": uid, "name": name, "input": args}]


def result(uid, data):
    return [{"type": "tool_result", "tool_use_id": uid, "content": json.dumps(data, ensure_ascii=False)}]


@pytest.fixture
def session(home, make_job):
    """两轮讨论：第一轮两方独立回答，第二轮把结果交给 GPT 复核。"""
    make_job("codex", "job_1", codex_events("GPT 一"), created="2026-01-01T00:01:00+00:00", finished="2026-01-01T00:03:00+00:00")
    make_job("agy", "job_2", agy_events("Gemini 一"), created="2026-01-01T00:01:05+00:00", finished="2026-01-01T00:02:00+00:00")
    make_job("codex", "job_3", codex_events("GPT 二"), created="2026-01-01T00:05:00+00:00", finished="2026-01-01T00:06:00+00:00")
    path = home / "claude" / "projects" / "p" / "sid-1.jsonl"
    path.parent.mkdir(parents=True)
    todo = [{"content": "第一轮：独立判断", "status": "in_progress"}, {"content": "第二轮：交叉质询", "status": "pending"}]
    lines = [json.dumps({"type": "custom-title", "customTitle": "测试讨论"}, ensure_ascii=False, separators=(",", ":")),
             line("user", "00:01", "请和两方讨论"), line("assistant", "00:30", use("p1", "mcp__x__update_plan", {"items": todo})),
             line("assistant", "01:00", use("u1", "mcp__codex__codex", {"prompt": "问题"})),
             line("assistant", "01:05", use("u2", "mcp__agy__agy", {"prompt": "问题"})),
             line("user", "02:00", result("u2", {"job_id": "job_2", "response": "Gemini 一"})),
             line("user", "03:00", result("u1", {"job_id": "job_1", "final_message": "GPT 一"})),
             line("assistant", "04:30", use("p2", "mcp__x__update_plan", {"advance": True})),
             line("assistant", "05:00", use("u3", "mcp__codex__codex_continue", {"prompt": "复核"})),
             line("user", "06:00", result("u3", {"job_id": "job_3", "final_message": "GPT 二"}))]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def core_for(home):
    core = Core(index=SessionIndex(cache=home / "index.json"))
    core.refresh()
    return core


def test_session_is_one_discussion_with_rounds(home, session):
    core = core_for(home)
    [disc] = core.overview()["discussions"]
    assert (disc["title"], disc["codex"], disc["agy"], disc["project"]) == ("测试讨论", 2, 1, "work")
    line_ = core.timeline("sid-1")
    assert [(b["title"], len(b["jobs"])) for b in line_["batches"]] == [("第一轮：独立判断", 2), ("第二轮：交叉质询", 1)]
    assert [e["text"] for e in line_["entries"] if e["type"] == "reply"] == ["Gemini 一", "GPT 一", "GPT 二"]
    assert core.overview(core.version)["same"]


def test_index_reads_only_appended_part(home, session):
    first = core_for(home)
    offset = first.index.files[str(session)]["offset"]
    with session.open("a", encoding="utf-8") as fh:
        fh.write(line("assistant", "07:00", use("u4", "mcp__codex__codex", {"prompt": "只在会话里"})) + "\n" + '{"未写完')
    again = SessionIndex(cache=home / "index.json")
    assert again.files[str(session)]["offset"] == offset
    core = Core(index=again)
    core.refresh()
    assert core.overview()["discussions"][0]["codex"] == 3  # 没有任务目录的调用由会话记录还原


def test_script_launched_job_is_inferred(home, session, make_job):
    make_job("agy", "job_20260101-001000_abcdef", agy_events("脚本"), created="2026-01-01T00:10:00+00:00", finished="2026-01-01T00:11:00+00:00")
    with session.open("a", encoding="utf-8") as fh:
        fh.write(line("assistant", "10:05", [{"type": "text", "text": "已启动 job_20260101-001000_abcdef"}]) + "\n")
    replies = [e for e in core_for(home).timeline("sid-1")["entries"] if e["type"] == "reply"]
    assert [e["job"]["inferred"] for e in replies] == [False, False, False, True]


def test_unlinked_jobs_group_by_folder(home, make_job):
    make_job("codex", "job_1", codex_events("甲"))
    [disc] = core_for(home).overview()["discussions"]
    assert (disc["kind"], disc["project"]) == ("folder", home.name)


def test_outputs_split_written_and_mentioned(home, make_job):
    for name, stamp in (("new.md", 1767225630), ("old.md", 1000000000)):  # new.md 的修改时间落在任务期间
        (home / name).write_text("x", encoding="utf-8")
        os.utime(home / name, (stamp, stamp))
    make_job("codex", "job_1", codex_events("写好了 `new.md`，参考 `old.md` 和 `none.md`"))
    core = core_for(home)
    disc = core.overview()["discussions"][0]["id"]
    reply = core.timeline(disc)["entries"][-1]
    assert ([f["name"] for f in reply["made"]], [f["name"] for f in reply["refs"]]) == (["new.md"], ["old.md"])
    assert {f["name"]: f["kind"] for f in core.discussion_files(disc)["files"]} == {"new.md": "changed", "old.md": "mentioned"}


def test_search(home, session):
    core = core_for(home)
    assert [(h["disc"], h["who"], h["entry"]) for h in core.search("gemini 一")["hits"]] == [("sid-1", "agy", "a:agy-cli-mcp/agy/job_2")]
    # 主会话里用户说的话也能搜到，编号能在对话里找到
    said = core.search("请和两方讨论")["hits"]
    assert [h["who"] for h in said] == ["user"]
    assert said[0]["entry"] in [e["id"] for e in core.timeline("sid-1")["entries"]]
    assert core.search("请和两方讨论", within=[])["hits"] == []
    assert core.search("一", limit=1, each=1)["more"]
