"""子代理及多层子代理的对话。"""

import io
import json
import os
import re
import time
from datetime import UTC, datetime

import pytest
from test_core import core_for, line, use

from claude_subagent_tree import files, sessions
from claude_subagent_tree.core import Core, epoch
from claude_subagent_tree.sessions import SessionIndex


def text(value):
    return [{"type": "text", "text": value}]


def output(uid, value, **extra):
    return [{"type": "tool_result", "tool_use_id": uid, "content": value, **extra}]


@pytest.fixture
def team(home):
    """主会话派出甲，甲再派出乙；丙的上级记录已经不在。没有用到 GPT 和 Gemini。"""
    main = home / "claude" / "projects" / "p" / "sid-9.jsonl"
    folder = main.with_suffix("") / "subagents"
    folder.mkdir(parents=True)
    main.write_text("\n".join([line("user", "00:01", "请调查"), line("assistant", "00:02", use("t1", "Agent", {"description": "甲", "prompt": "查资料"}))]) + "\n",
                    encoding="utf-8")

    def agent(name, lines, **meta):
        (folder / f"agent-{name}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (folder / f"agent-{name}.meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")

    agent("a1", [line("user", "00:03", "查资料"), line("assistant", "00:04", [{"type": "thinking", "thinking": "先想"}, {"type": "thinking", "thinking": ""}]),
                 line("assistant", "00:05", use("w1", "Write", {"file_path": "out.md", "content": "x"})), line("user", "00:06", output("w1", "好")),
                 line("assistant", "00:07", use("t2", "Agent", {"description": "乙", "prompt": "细查"})), line("user", "00:20", output("t2", "乙的结论")),
                 line("assistant", "00:21", text("甲的结论"))],
          description="甲", toolUseId="t1", agentType="general-purpose", pickedEffortModel="claude-opus-x", finished=True)
    agent("b2", [line("user", "00:08", "细查"), line("assistant", "00:09", use("c1", "Bash", {"command": "ls"})),
                 line("user", "00:10", output("c1", "很长" * 5000, is_error=True)), line("assistant", "00:18", use("h1", "SubagentHandback", {"message": "乙的结论"})),
                 line("assistant", "00:19", text("已交回"))],
          description="乙", toolUseId="t2", parentAgentId="a1", finished=True)
    agent("c3", [line("user", "00:30", "独立任务")], description="丙", toolUseId="t9", parentAgentId="gone")
    return folder


def test_session_with_only_subagents_is_listed(home, team):
    core = core_for(home)
    [disc] = core.overview()["discussions"]
    assert (disc["kind"], disc["subs"], disc["codex"], disc["agy"]) == ("session", 3, 0, 0)
    entries = core.timeline("sid-9")["entries"]
    assert all(e["near"] for e in entries)
    assert next(e for e in entries if e["type"] == "subagent")["agent"] == "a1"


def test_tree_links_children_to_parents(home, team):
    agents = {a["id"]: a for a in core_for(home).subagents("sid-9")["agents"]}
    assert [(a["title"], a["parent"], a["tools"], a["status"]) for a in agents.values()][:2] == [("甲", None, 2, "completed"), ("乙", "a1", 1, "completed")]
    assert [a["level"] for a in agents.values()] == [1, 2, 1]
    assert (agents["c3"]["parent"], agents["c3"]["orphan"]) == (None, True)


def test_transcript_has_steps_files_and_origin(home, team):
    core = core_for(home)
    top = core.agent_transcript("sid-9", "a1")
    assert [i["type"] for i in top["items"]] == ["task", "reasoning", "tool", "tool", "message"]
    assert top["blank"] == 1
    assert (top["items"][3]["agent"], top["items"][3]["prompt"], top["items"][3]["reply"]) == ("b2", "细查", "乙的结论")
    assert [f["name"] for f in top["made"]] == ["out.md"]
    nested = core.agent_transcript("sid-9", "b2")
    assert (nested["info"]["use_id"], [c["id"] for c in nested["chain"]]) == ("t2", ["a1"])
    step = nested["items"][1]
    assert (step["ok"], "output" in step) == (False, False)  # 输入输出在点开时才取
    short, full = core.agent_step("sid-9", "b2", "c1"), core.agent_step("sid-9", "b2", "c1", True)
    assert (short["cut"], full["cut"], len(full["output"])) == (True, False, 10000)
    assert core.agent_step("sid-9", "b2", "没有这一次") == {"missing": True}
    assert core.agent_transcript("sid-9", "b2", nested["size"])["same"]
    assert core.agent_transcript("sid-9", "不存在")["missing"]


def test_main_session_opens_the_same_way(home, team):
    main = core_for(home).agent_transcript("sid-9", "main")
    assert [i["type"] for i in main["items"]] == ["task", "tool"]
    assert (main["items"][1]["agent"], main["items"][1]["reply"]) == ("a1", "甲的结论")


def test_search_and_updates_cover_subagents(home, team):
    core = core_for(home)
    assert [h["agent"] for h in core.search("乙的结论")["hits"]] == ["b2"]
    assert core.subagent_reply("sid-9", "t2")["text"] == "乙的结论"
    assert core.subagent_reply("sid-9", "t1")["text"] == "甲的结论"
    with (team / "agent-c3.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(line("assistant", "00:40", text("后来补上的内容")) + "\n")
    core.refresh()
    assert [h["agent"] for h in core.search("后来补上")["hits"]] == ["c3"]


def test_records_stay_visible_without_main_session(home, team):
    (home / "claude" / "projects" / "p" / "sid-9.jsonl").unlink()
    core = core_for(home)
    assert core.overview()["discussions"][0]["subs"] == 3
    assert core.timeline("sid-9")["entries"] == []
    assert core.agent_transcript("sid-9", "a1")["items"][0]["text"] == "查资料"
    assert core.agent_transcript("sid-9", "main")["missing"]


HEAD = "[Subagent hand-back] The text below is the final report of a subagent this session delegated to. The report follows:\n"


def peer(at, body, sender="a1", busy=False, **extra):
    """其他代理发来的消息在记录里的两种写法：空闲时收到的和正在工作时收到的。"""
    origin = {"kind": "peer", "from": sender, "body": body, **extra}
    if busy:
        return json.dumps({"type": "attachment", "timestamp": f"2026-01-01T00:{at}.000Z",
                           "attachment": {"type": "queued_command", "prompt": body, "origin": origin}}, ensure_ascii=False, separators=(",", ":"))
    return json.dumps(json.loads(line("user", at, body)) | {"isMeta": True, "origin": origin}, ensure_ascii=False, separators=(",", ":"))


@pytest.fixture
def exchange(home):
    """主会话派出甲，中途补发一条消息；甲交回两次，一次在主会话空闲时收到，一次在它工作时收到。"""
    work = home / "work"
    work.mkdir(exist_ok=True)
    main = home / "claude" / "projects" / "p" / "sid-8.jsonl"
    folder = main.with_suffix("") / "subagents"
    folder.mkdir(parents=True)

    def stamp(name, seconds):
        path = work / name
        path.write_text("x", encoding="utf-8")
        when = epoch(f"2026-01-01T00:{seconds}.000Z")
        os.utime(path, (when, when))
        return path

    first, second, other = stamp("一稿.md", "00:05"), stamp("终稿.md", "00:25"), stamp("无关.md", "00:50")
    main.write_text("\n".join([
        line("user", "00:01", "请调查"), line("assistant", "00:02", use("t1", "Agent", {"description": "甲", "prompt": "查资料"})),
        peer("00:10", HEAD + "  第一次结论\n    缩进的一行"),
        line("assistant", "00:12", use("m1", "SendMessage", {"to": "a1", "message": "再补一份终稿"})),
        line("assistant", "00:13", use("m2", "SendMessage", {"to": "别的会话", "message": "与子代理无关"})),
        peer("00:30", HEAD + "  第二次结论", busy=True), peer("00:31", "来自别的会话", sender="别的会话")]) + "\n", encoding="utf-8")
    note = json.loads(line("user", "00:15", "The coordinator sent a message while you were working:\n再补一份终稿\n\nAddress this before completing your current task."))
    (folder / "agent-a1.jsonl").write_text("\n".join([
        line("user", "00:03", "查资料"),
        line("assistant", "00:04", use("c1", "Bash", {"command": f"cd '{work.as_posix()}' && python make.py > 一稿.md; cat 无关.md"})), line("user", "00:06", output("c1", "好")),
        line("assistant", "00:09", use("h1", "SubagentHandback", {"message": "第一次结论"})),
        json.dumps(note | {"isMeta": True, "origin": {"kind": "coordinator"}}, ensure_ascii=False, separators=(",", ":")),
        line("assistant", "00:24", use("c2", "Bash", {"command": f"python make.py '{second.as_posix()}'"})), line("user", "00:26", output("c2", "好")),
        line("assistant", "00:28", use("h2", "SubagentHandback", {"message": "第二次结论"}))]) + "\n", encoding="utf-8")
    (folder / "agent-a1.meta.json").write_text(json.dumps({"description": "甲", "toolUseId": "t1", "finished": True}, ensure_ascii=False), encoding="utf-8")
    return [first, second, other]


def test_exchange_with_subagent_is_in_conversation(home, exchange):
    core = core_for(home)
    entries = [e for e in core.timeline("sid-8")["entries"] if e["type"] != "user"]
    assert [(e["type"], e["agent"], e["text"]) for e in entries] == [
        ("subagent", "a1", "查资料"), ("report", "a1", "第一次结论\n  缩进的一行"), ("followup", "a1", "再补一份终稿"), ("report", "a1", "第二次结论")]
    assert entries[0]["handed"] and entries[0]["made"] == []
    # 每次交回只列上一次交回之后产生的文件；只读过、没有在命令执行期间变动的不算
    assert [[f["name"] for f in e["made"]] for e in entries if e["type"] == "report"] == [["一稿.md"], ["终稿.md"]]
    main = core.agent_transcript("sid-8", "main")["items"]
    assert [i["type"] for i in main] == ["task", "tool", "report", "followup", "tool", "report"]
    sub = core.agent_transcript("sid-8", "a1")
    assert [i["text"] for i in sub["items"] if i["type"] == "note"] == ["再补一份终稿"]
    assert [f["name"] for f in sub["made"]] == ["一稿.md", "终稿.md"]
    [team] = core.discussion_files("sid-8")["agents"]
    assert (team["title"], [f["name"] for f in team["files"]]) == ("甲", ["一稿.md", "终稿.md"])


def test_files_without_report_stay_on_dispatch(home, team):
    first = next(e for e in core_for(home).timeline("sid-9")["entries"] if e["type"] == "subagent")
    assert (first["handed"], [f["name"] for f in first["made"]]) == (False, ["out.md"])


def test_long_text_does_not_slow_down_scan():
    began = time.perf_counter()
    assert files.written_by("a" * 200_000 + " " + "a." * 100_000, "C:/", 0, 1, {}) == []
    assert time.perf_counter() - began < 2


def session(home, name, main, **subs):
    """写出一场会话；subs 的每一项是 (记录行, 说明文件内容)。"""
    path = home / "claude" / "projects" / "p" / f"{name}.jsonl"
    folder = path.with_suffix("") / "subagents"
    folder.mkdir(parents=True)
    path.write_text("\n".join(main) + "\n", encoding="utf-8")
    for key, (rows, meta) in subs.items():
        (folder / f"agent-{key}.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
        (folder / f"agent-{key}.meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return folder


def dispatch(at, uid, title):
    return line("assistant", at, use(uid, "Agent", {"description": title, "prompt": title + "的任务"}))


def test_other_messages_are_not_reports(home):
    """上级补发给下一层的消息、下级中途发来的消息，都不能当成交回的结果。"""
    session(home, "s1", [line("user", "00:01", "开始"), dispatch("00:02", "t1", "组长"), peer("00:20", "进度：做了一半", sender="lead"),
                         line("user", "00:40", output("t1", "组长的最终结论"))],
            lead=([line("user", "00:03", "组长的任务"), line("assistant", "00:04", use("w", "Write", {"file_path": "C:/work/组长.md"})),
                   line("user", "00:05", output("w", "好")), dispatch("00:06", "t2", "组员"), peer("00:30", "x", sender="mate", handback=True, handbackReportText="组员结论"),
                   line("assistant", "00:39", text("组长的最终结论"))], {"description": "组长", "toolUseId": "t1"}),
            mate=([line("user", "00:07", "组员的任务"), peer("00:10", "请先看第二节", sender="lead"),
                   line("assistant", "00:29", use("h", "SubagentHandback", {"message": "组员结论"}))],
                  {"description": "组员", "toolUseId": "t2", "parentAgentId": "lead"}))
    core = core_for(home)
    launch, note = [e for e in core.timeline("s1")["entries"] if e["type"] in ("subagent", "report", "note")]
    assert (launch["handed"], [f["name"] for f in launch["made"]]) == (False, ["组长.md"])
    assert (note["type"], note["agent"], note["text"], note.get("made")) == ("note", "lead", "进度：做了一半", None)
    assert [(i["type"], i["agent"], i["text"]) for i in core.agent_transcript("s1", "mate")["items"] if i.get("from")] == [("note", "lead", "请先看第二节")]
    assert [(i["type"], i["text"]) for i in core.agent_transcript("s1", "lead")["items"] if i.get("from")] == [("report", "组员结论")]


def test_rework_lists_file_again_and_failed_write_is_ignored(home):
    session(home, "s2", [dispatch("00:01", "t1", "甲"), peer("00:10", HEAD + "  一稿"), peer("00:20", HEAD + "  已改")],
            a1=([line("user", "00:02", "甲的任务"), line("assistant", "00:03", use("w", "Write", {"file_path": "C:/work/out.md"})), line("user", "00:04", output("w", "好")),
                 line("assistant", "00:12", use("e", "Edit", {"file_path": "C:/work/out.md"})), line("user", "00:13", output("e", "好")),
                 line("assistant", "00:14", use("f", "Edit", {"file_path": "C:/work/没改成.md"})), line("user", "00:15", output("f", "没找到", is_error=True))],
                {"description": "甲", "toolUseId": "t1"}))
    core = core_for(home)
    reports = [e for e in core.timeline("s2")["entries"] if e["type"] == "report"]
    assert [[(f["name"], f["kind"]) for f in e["made"]] for e in reports] == [[("out.md", "write")], [("out.md", "update")]]
    assert [f["name"] for f in core.discussion_files("s2")["agents"][0]["files"]] == ["out.md"]


def test_files_appear_after_index_catches_up(home):
    folder = session(home, "s3", [dispatch("00:01", "t1", "甲")], a1=([line("user", "00:02", "甲的任务")], {"description": "甲", "toolUseId": "t1"}))
    core = core_for(home)
    with (folder / "agent-a1.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(line("assistant", "00:03", use("w", "NotebookEdit", {"notebook_path": "C:/work/late.ipynb"})) + "\n" + line("user", "00:04", output("w", "好")) + "\n")
    early = core.agent_transcript("s3", "a1")
    core.refresh()
    late = core.agent_transcript("s3", "a1", early["size"])
    assert "same" not in late and [f["name"] for f in late["made"]] == ["late.ipynb"]
    assert core.agent_transcript("s3", "a1", late["size"])["same"]


@pytest.mark.parametrize("step", [False, True])
def test_every_report_claims_its_files(home, step):
    """文件只写在交回内容里时也要认出来，而且与分几次读入无关；别人写过的文件不能算到只读审阅的子代理名下。"""
    for name in ("r1.md", "both.md", "app.py"):
        (home / name).write_text("x", encoding="utf-8")
        os.utime(home / name, (epoch("2026-01-01T00:00:05Z"),) * 2)
    first = line("assistant", "00:08", use("h1", "SubagentHandback", {"message": f"见 `{home / 'r1.md'}` 和 `{home / 'both.md'}`"}))
    second = line("assistant", "00:15", use("h2", "SubagentHandback", {"message": f"见 `{home / 'both.md'}`"}))
    begin = line("user", "00:02", "甲的任务")
    folder = session(home, "s4", [dispatch("00:01", "t1", "甲"), dispatch("00:01", "t2", "审阅"), dispatch("00:01", "t3", "丙"),
                                  peer("00:09", HEAD + "  一"), peer("00:16", HEAD + "  二")],
                     a1=([begin, first] if step else [begin, first, second], {"description": "甲", "toolUseId": "t1"}),
                     b2=([begin, line("assistant", "00:08", use("h", "SubagentHandback", {"message": f"`{home / 'app.py'}` 没有问题"}))], {"description": "审阅", "toolUseId": "t2"}),
                     c3=([begin, line("assistant", "00:04", use("w", "Edit", {"file_path": str(home / "app.py")})), line("user", "00:05", output("w", "好"))],
                         {"description": "丙", "toolUseId": "t3"}))
    core = core_for(home)
    if step:
        with (folder / "agent-a1.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(second + "\n")
        core.refresh()
    reports = [e for e in core.timeline("s4")["entries"] if e["type"] == "report"]
    assert {f["name"] for f in reports[0]["made"]} == {"r1.md", "both.md"}
    assert {a["title"]: [f["name"] for f in a["files"]] for a in core.discussion_files("s4")["agents"] if a["title"] != "甲"} == {"丙": ["app.py"]}


def test_subagent_that_used_gpt_shows_its_own_children(home):
    session(home, "s5", [dispatch("00:01", "t1", "组长")],
            lead=([line("user", "00:02", "组长的任务"), line("assistant", "00:03", use("g", "mcp__codex__codex", {"prompt": "看看"})), line("user", "00:04", output("g", "可以")),
                   line("assistant", "00:05", use("w", "Write", {"file_path": "C:/work/a8.md"})), line("user", "00:06", output("w", "好")), dispatch("00:07", "t2", "组员")],
                  {"description": "组长", "toolUseId": "t1"}),
            mate=([line("user", "00:08", "组员的任务"), line("assistant", "00:09", text("组员结论"))], {"description": "组员", "toolUseId": "t2", "parentAgentId": "lead"}))
    core = core_for(home)
    child = next(e for e in core.timeline("s5")["entries"] if e.get("agent") == "mate")
    assert (child["title"], core.subagent_reply("s5", child["id"][2:])["text"]) == ("组员", "组员结论")
    listed = core.discussion_files("s5")
    assert [f["name"] for f in listed["files"]] == [] and [f["name"] for f in listed["agents"][0]["files"]] == ["a8.md"]


def test_new_exchange_changes_revision(home, exchange):
    core = core_for(home)
    before = core.overview()["discussions"][0]["rev"]
    with (home / "claude" / "projects" / "p" / "sid-8.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(line("assistant", "00:40", use("m9", "SendMessage", {"to": "a1", "message": "再看一遍"})) + "\n")
    core.refresh()
    assert core.overview()["discussions"][0]["rev"] != before


def test_broken_characters_do_not_block_list_or_cache(home):
    title = json.dumps({"type": "custom-title", "customTitle": "\ud83d 残缺"}, separators=(",", ":"))
    session(home, "s6", [title, dispatch("00:01", "t1", "甲")], a1=([line("user", "00:02", "甲的任务")], {"description": "甲", "toolUseId": "t1"}))
    assert len(core_for(home).overview()["discussions"]) == 1
    assert core_for(home).index.files and (home / "index.json").is_file()


def ago(text, seconds):
    """把一行记录的时间改成若干秒以前。"""
    return re.sub(r"2026-01-01T00:\d\d:\d\d(?:\.\d+)?Z", datetime.fromtimestamp(time.time() - seconds, UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z"), text)


def test_running_depends_on_the_last_message_not_the_file_time(home):
    """记录文件的修改时间会被别的程序改动，不能因此把早已停下的子代理当成在运行。"""
    parts = {"old": (6 * 86400, None), "new": (30, None), "boss": (3000, None), "kid": (30, "boss"), "done": (30, None)}
    folder = session(home, "s9", [line("user", "00:01", "开始")], **{k: ([ago(line("user", "00:03", k), s)], {"description": k, "toolUseId": k, "parentAgentId": p} | ({"finished": True} if k == "done" else {})) for k, (s, p) in parts.items()})
    core = core_for(home)

    def states():
        assert {a["title"] for a in core.overview()["discussions"][0]["live"]} == {a["title"] for a in core.subagents("s9")["agents"] if a["status"] == "running"}
        return {a["title"]: a["status"] for a in core.subagents("s9")["agents"]}

    assert states() == {"old": "lost", "new": "running", "boss": "running", "kid": "running", "done": "completed"}  # boss 在等 kid
    (folder / "agent-kid.meta.json").write_text(json.dumps({"description": "kid", "toolUseId": "kid", "parentAgentId": "boss", "finished": True}), encoding="utf-8")
    core.refresh()
    assert states()["boss"] == "lost"


def test_follow_reads_only_the_session_on_screen(home):
    """正在显示的会话单独检查：刚派出的子代理要立即出现，其他会话不受影响。"""
    folder = session(home, "s7", [line("user", "00:01", "开始")])
    session(home, "s8", [line("user", "00:01", "另一场"), dispatch("00:02", "t9", "别的")], b1=([line("user", "00:03", "别的任务")], {"description": "别的", "toolUseId": "t9"}))
    core = core_for(home)
    assert not core.follow()  # 没有正在显示的讨论
    core.overview(None, "s8")
    main = folder.parent.with_suffix(".jsonl")
    with main.open("a", encoding="utf-8") as fh:
        fh.write(dispatch("00:02", "t1", "甲") + "\n")
    (folder / "agent-a1.jsonl").write_text(ago(line("user", "00:03", "甲的任务"), 5) + "\n", encoding="utf-8")
    (folder / "agent-a1.meta.json").write_text(json.dumps({"description": "甲", "toolUseId": "t1"}), encoding="utf-8")
    assert not core.follow()  # 显示的是 s8，不去读 s7
    known = set(core.index.files)
    core.refresh()
    before = core.overview(None, "s7")
    disc = next(d for d in before["discussions"] if d["id"] == "s7")
    assert [a["title"] for a in disc["live"]] == ["甲"]
    assert known < set(core.index.files)

    with (folder / "agent-a1.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(ago(line("assistant", "00:04", use("b", "Bash", {"command": "ls"})), 1) + "\n")
    assert core.follow() and not core.follow()
    core.refresh(scan=False)
    after = core.overview(before["version"], "s7")
    assert next(d for d in after["discussions"] if d["id"] == "s7")["live"][0]["tools"] == 1

    (folder / "agent-a1.meta.json").write_text(json.dumps({"description": "甲", "toolUseId": "t1", "finished": "2026-01-01T00:00:09Z"}), encoding="utf-8")
    assert core.follow()  # 只有说明文件变化时也要发现它已结束
    core.refresh(scan=False)
    assert next(d for d in core.overview()["discussions"] if d["id"] == "s7")["live"] == []


def test_reader_continues_where_it_stopped(home):
    """记录增加后只读新增部分；没写完的半行等写完再读；文件被重写时从头读。"""
    folder = session(home, "s9", [line("user", "00:01", "开始")])
    main = folder.parent.with_suffix(".jsonl")
    core = core_for(home)
    core.index.refresh()
    reader = core._reader(str(main), "full")
    assert [i["text"] for i in reader.read()] == ["开始"]
    call, result = line("assistant", "00:02", use("c", "Bash", {"command": "ls"})), line("user", "00:03", output("c", "结果"))
    with main.open("a", encoding="utf-8") as fh:
        fh.write(call + "\n" + result[:40])
    assert [i.get("ok") for i in reader.read()] == [None, None]
    with main.open("a", encoding="utf-8") as fh:
        fh.write(result[40:] + "\n")
    assert reader.read()[1]["ok"] is True
    assert (reader.step("c", 100)["input"], reader.step("c", 100)["output"]) == ("ls", "结果")
    assert core._reader(str(main), "full") is reader
    main.write_text(line("user", "00:09", "新") + "\n", encoding="utf-8")
    assert [i["text"] for i in core._reader(str(main), "full").read()] == ["新"]


def test_first_scan_shows_recent_sessions_early(home, monkeypatch):
    for n in range(3):
        session(home, f"n{n}", [dispatch("00:01", "t1", "甲")], a1=([line("user", "00:02", f"第{n}场")], {"description": "甲", "toolUseId": "t1"}))
        for f in (home / "claude" / "projects" / "p").rglob(f"n{n}*/**/*.jsonl"):
            os.utime(f, (1000 + n, 1000 + n))
        os.utime(home / "claude" / "projects" / "p" / f"n{n}.jsonl", (1000 + n, 1000 + n))
    clock = iter(range(0, 1000, 2))
    monkeypatch.setattr("claude_subagent_tree.sessions.time.monotonic", lambda: next(clock))
    index, seen = SessionIndex(root=home / "claude" / "projects"), []
    index.refresh(tick=lambda: seen.append(len(index.files)))
    assert seen == [1, 2, 6, 6, 6, 6] and index.ready  # 主会话读完时，子代理也都登记上了
    assert "n2" in next(iter(index.files))


def test_listed_before_subagents_are_read(home):
    session(home, "s1", [dispatch("00:01", "t1", "甲")], a1=([line("user", "00:02", "做甲"), line("assistant", "00:03", text("做完"))],
                                                          {"description": "甲", "toolUseId": "t1", "finished": True}))
    core, shown = Core(index=SessionIndex(cache=home / "index.json")), []
    regroup = core._regroup

    def tick():
        regroup()
        shown.append((core.overview()["discussions"][0], core.subagents("s1")["agents"][0]))

    core._regroup = tick
    core.refresh()
    (early, agent), (final, done) = shown[0], shown[-1]
    assert (early["subs"], early["size"], early["last"]) == (1, final["size"], epoch("2026-01-01T00:00:01+00:00"))
    assert (agent["title"], agent["status"], agent["finished"]) == ("甲", "completed", None)
    assert early["rev"] != final["rev"] and done["finished"] == epoch("2026-01-01T00:00:03+00:00")


@pytest.mark.parametrize("broken", [False, True])
def test_parallel_scan_gives_the_same_result(home, monkeypatch, broken):
    """几个进程同时扫描的结果与逐个扫描一致；扫描进程中途退出时，在本进程里接着扫。"""
    for n in range(6):
        session(home, f"甲 {n}", [dispatch("00:01", "t1", "甲")], a1=([line("user", "00:02", f"第{n}场"), line("assistant", "00:03", text("😀完"))],
                                                                 {"description": "甲", "toolUseId": "t1"}))
    root = home / "claude" / "projects"
    plain = SessionIndex(root=root)
    plain.refresh()
    monkeypatch.setattr(sessions, "PARALLEL_FROM", 0)
    monkeypatch.setattr(sessions.os, "cpu_count", lambda: 8)
    asked, ask = [], sessions._ask_worker

    def spy(proc, path, rec):
        if broken and len(asked) >= 2:
            # 断开输入让它自己退出。不用 kill：虚拟环境的 python.exe 只是启动器，真正的扫描进程过一会儿才结束，还可能接着回答
            proc.stdin.close()
            proc.stdin = io.BytesIO()
        asked.append(ask(proc, path, rec))
        return asked[-1]

    monkeypatch.setattr(sessions, "_ask_worker", spy)
    index = SessionIndex(root=root)
    index.refresh()
    assert index.files == plain.files and index.ready and index.progress == 1
    assert len(asked) == 12 if not broken else 2 <= len(asked) < 12


def test_overview_gives_what_the_sidebar_sorts_by(home):
    """创建时间和最近更新取自会话记录本身，大小包含子代理的记录。"""
    folder = session(home, "s8", [line("user", "00:01", "开始"), dispatch("00:02", "t1", "甲"), line("assistant", "00:30", text("说完了"))],
                     a1=([line("user", "00:03", "做甲")], {"description": "甲", "toolUseId": "t1"}))
    main = folder.parent.with_suffix(".jsonl")
    core = core_for(home)
    core.refresh()
    disc = core.overview()["discussions"][0]
    assert (disc["created"], disc["last"]) == (epoch("2026-01-01T00:00:01+00:00"), epoch("2026-01-01T00:00:30+00:00"))
    assert disc["size"] == main.stat().st_size + sum(f.stat().st_size for f in folder.glob("*.jsonl"))


def test_large_results_are_packed():
    import base64
    import zlib

    from claude_subagent_tree.main import pack

    small, large = {"a": "短"}, {"a": "长" * 100_000}
    assert pack(small) is small
    assert json.loads(zlib.decompress(base64.b64decode(pack(large)["packed"]))) == large


def test_rewritten_record_is_read_again(home):
    """撤回一条后又继续写，文件比上次还长，也要发现并从头读；旧缓存没有校验值时照常使用。"""
    def user(at, words):
        return line("user", at, words) + "\n"

    main = session(home, "s7", [line("user", "00:01", "保留"), line("user", "00:02", "被撤回")], a1=([line("user", "00:03", "任务")], {})).parent.with_suffix(".jsonl")
    core = core_for(home)
    core.refresh()
    full, events = core._reader(str(main), "full"), core._reader(str(main), "claude")
    assert [len(full.read()), len(events.read())] == [2, 2]
    title = json.dumps({"type": "custom-title", "customTitle": "新标题"}, ensure_ascii=False, separators=(",", ":")) + "\n"
    main.write_text(user("00:01", "保留") + title + user("00:04", "较长的新内容" * 20) + user("00:05", "再一条"), encoding="utf-8")
    for reader in (full, events):
        assert [i["text"][:4] for i in reader.read()] == ["保留", "较长的新", "再一条"]
    core.refresh()
    assert core.overview()["discussions"][0]["title"] == "新标题"
    old = core.index.files[str(main)]
    del old["tail"]
    with main.open("a", encoding="utf-8") as fh:
        fh.write(user("00:06", "追加"))
    core.refresh()
    assert core.index.files[str(main)] is old and old["tail"]


@pytest.mark.parametrize("broken", [
    b'{"type":"user","cwd":"C:\\\\\xff","timestamp":"2026-01-01T00:00:02Z","message":{"content":"x"}}',
    b'{"type":"user","message":"text"}', b'["\"type\":\"user\"",{"type":"user"}]',
    b'{"type":"assistant","message":{"content":[{"type":"tool_use","id":"p","name":"mcp__x__update_plan","input":{"done":3}}]}}'])
def test_one_malformed_line_does_not_stop_reading(home, broken):
    folder = session(home, "s6", [line("user", "00:01", "开始"), dispatch("00:02", "t1", "甲")], a1=([line("user", "00:03", "任务")], {"description": "甲", "toolUseId": "t1"}))
    for path in (folder.parent.with_suffix(".jsonl"), folder / "agent-a1.jsonl"):
        with path.open("ab") as fh:
            fh.write(broken + b"\n" + line("user", "00:09", "之后").encode() + b"\n")
    core = core_for(home)
    core.refresh()
    assert core.index.ready
    assert "之后" in [e.get("text") for e in core.timeline("s6")["entries"]]
    assert "之后" in [i.get("text") for i in core.agent_transcript("s6", "a1")["items"]]


def test_drive_root_has_a_name():
    from claude_subagent_tree.core import folder_name

    assert [folder_name(p) for p in ("E:\\", "E:\\a\\b\\", None)] == ["E:\\", "b", "?"]


def test_plain_sessions_are_listed(home):
    """没有派过子代理、也没有找过 GPT 或 Gemini 的会话也在列表里，用第一句话作名称；没有内容的不列。"""
    session(home, "p1", [line("user", "00:01", "只是问个问题"), line("assistant", "00:02", text("答案"))])
    session(home, "p2", [json.dumps({"type": "summary"})])
    core = core_for(home)
    core.refresh()
    found = core.overview()["discussions"]
    assert [(d["id"], d["title"], d["subs"], d["codex"], d["agy"]) for d in found] == [("p1", "只是问个问题", 0, 0, 0)]
    assert [e["type"] for e in core.timeline("p1")["entries"]] == ["user", "claude"]
    assert [i["type"] for i in core.agent_transcript("p1", "main")["items"]] == ["task", "message"]


def test_new_subagent_counts_as_a_change(home):
    """上级的记录没有变化，但它派出的子代理刚出现或刚完成，也要重新显示。"""
    folder = session(home, "s5", [line("user", "00:01", "开始"), dispatch("00:02", "t1", "甲")])
    core = core_for(home)
    core.refresh()
    first = core.agent_transcript("s5", "main")
    assert core.agent_transcript("s5", "main", first["size"])["same"]
    (folder / "agent-a1.jsonl").write_text(line("user", "00:03", "甲的任务") + "\n", encoding="utf-8")
    meta = {"description": "甲", "toolUseId": "t1"}
    (folder / "agent-a1.meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    core.refresh()
    second = core.agent_transcript("s5", "main", first["size"])
    assert second["items"][1]["agent"] == "a1"
    (folder / "agent-a1.meta.json").write_text(json.dumps(meta | {"finished": True}, ensure_ascii=False), encoding="utf-8")
    os.utime(folder / "agent-a1.meta.json", (1, 1))
    core.refresh()
    assert "items" in core.agent_transcript("s5", "main", second["size"])


def test_title_of_a_session_that_just_started(home):
    """刚开始只有状态行的会话，用户说了第一句话之后要换成那句话；其他代理发来的消息不算。"""
    session(home, "p3", [json.dumps({"type": "summary"}), line("assistant", "00:01", text("准备好了"))])
    core = core_for(home)
    core.refresh()
    assert core.overview()["discussions"][0]["title"] != "真正的第一句"
    path = home / "claude" / "projects" / "p" / "p3.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line("user", "00:02", "真正的第一句") + "\n")
    core.refresh()
    assert core.overview()["discussions"][0]["title"] == "真正的第一句"


def test_search_keeps_every_kind_of_match(home):
    """任务、子代理的匹配再多，也不会把主会话里的发言挤掉。"""
    folder = session(home, "s6", [line("user", "00:01", "关键词在这里")])
    for i in range(20):
        (folder / f"agent-x{i}.jsonl").write_text(line("user", "00:03", f"关键词 {i}") + "\n", encoding="utf-8")
        (folder / f"agent-x{i}.meta.json").write_text(json.dumps({"description": f"子代理{i}"}, ensure_ascii=False), encoding="utf-8")
    core = core_for(home)
    core.refresh()
    found = core.search("关键词")
    assert found["more"]
    assert sum(h["who"] == "user" for h in found["hits"]) == 1
    assert sum("agent" in h for h in found["hits"]) == 12


def hook(at, kind, event, use_id, uid, **info):
    return json.dumps({"attachment": {"type": kind, "hookName": event, "toolUseID": use_id, "hookEvent": event.partition(":")[0], **info},
                       "type": "attachment", "uuid": uid, "timestamp": f"2026-01-01T00:{at}Z"}, ensure_ascii=False, separators=(",", ":"))


def test_hooks_are_listed_with_their_output(home, team):
    """每次 hook 列成一步，点开能看到命令和输出；加进对话的内容归到同一次；桌面端自己的内部回调不列。"""
    path = team / "agent-a1.jsonl"
    context = json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "请用中文"}}, ensure_ascii=False)
    stop = {"type": "system", "subtype": "stop_hook_summary", "timestamp": "2026-01-01T00:00:50Z", "hookErrors": [], "hookAdditionalContext": [], "stopReason": ""}
    with path.open("a", encoding="utf-8") as fh:
        fh.write("\n".join([
            hook("00:30", "hook_success", "PostToolUse:Bash", "u1", "h1", command="remind.ps1", stdout=context, stderr="", exitCode=0, durationMs=250),
            hook("00:30", "hook_additional_context", "PostToolUse:Bash", "u1", "h2", content=["请用中文"]),
            hook("00:31", "hook_success", "SubagentStart:x", "u2", "h3", command="start.ps1", stdout="好", exitCode=0),
            hook("00:31", "hook_additional_context", "SubagentStart", "u3", "h4", content=["编号不同，但紧跟在后面"]),
            hook("00:32", "hook_cancelled", "PostToolBatch", "u4", "h5", command="slow.ps1", timedOut=True, timeoutMs=10000),
            json.dumps(stop | {"uuid": "s1", "hookInfos": [{"command": "callback"}]}, separators=(",", ":")),
            json.dumps(stop | {"uuid": "s2", "hookInfos": [{"command": "callback"}, {"command": "check.ps1"}], "hookErrors": ["没有通过"]}, separators=(",", ":")),
        ]) + "\n")
    core = core_for(home)
    hooks = [i for i in core.agent_transcript("sid-9", "a1")["items"] if i["type"] == "hook"]
    assert [(h["id"], h["name"], h["ok"], h["ms"]) for h in hooks] == [
        ("h1", "PostToolUse:Bash", True, 250), ("h3", "SubagentStart:x", True, None), ("h5", "PostToolBatch", False, None), ("s2", "Stop", False, None)]
    steps = [core.agent_step("sid-9", "a1", h["id"]) for h in hooks]
    assert [s["input"] for s in steps] == ["remind.ps1", "start.ps1", "slow.ps1", "check.ps1"]
    assert [s["output"] for s in steps[:2]] == ["请用中文", "编号不同，但紧跟在后面\n\n好"]
    assert '"timedOut": true' in steps[2]["output"] and steps[3]["output"] == "没有通过"


def test_dispatch_shows_model_and_effort(home, team):
    meta = team / "agent-a1.meta.json"
    meta.write_text(json.dumps(json.loads(meta.read_text(encoding="utf-8")) | {"effort": "high"}), encoding="utf-8")
    entry = next(e for e in core_for(home).timeline("sid-9")["entries"] if e["type"] == "subagent")
    assert (entry["model"], entry["effort"]) == ("claude-opus-x", "high")
