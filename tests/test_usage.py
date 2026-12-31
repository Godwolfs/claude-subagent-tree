"""token 用量：读取、去重和汇总。"""

import json
import os

import pytest
import zstandard
from test_agents import team  # noqa: F401
from test_core import core_for, line

from claude_subagent_tree import jobs, sessions


def reply(at, uid, counts, model="claude-opus-5-6", effort="high", day="2026-01-01"):
    """counts 依次是：没用到缓存的输入、写入缓存、从缓存读取、输出、其中的思考。"""
    fresh, write, read, out, think = counts
    usage = {"input_tokens": fresh, "cache_creation_input_tokens": write, "cache_read_input_tokens": read, "output_tokens": out, "output_tokens_details": {"thinking_tokens": think}}
    return json.dumps({"type": "assistant", "timestamp": f"{day}T12:{at}Z", "cwd": "C:\\work", "effort": effort,
                       "message": {"id": uid, "model": model, "content": [], "usage": usage}}, separators=(",", ":"))


def write(home, name, lines, mtime=None):
    path = home / "claude" / "projects" / "p" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if mtime:
        os.utime(path, (mtime, mtime))
    return path


def test_a_reply_split_into_lines_counts_once(home):
    """一条回复的几行带着同一份用量，以最后一行为准；分两次读入时也一样。"""
    path = write(home, "s1.jsonl", [line("user", "00:01", "你好"), reply("00:02", "m1", (1, 10, 100, 5, 0))])
    core = core_for(home)
    with path.open("a", encoding="utf-8") as fh:
        fh.write("\n".join([reply("00:03", "m1", (1, 10, 100, 50, 20)), reply("00:04", "m2", (2, 0, 110, 7, 0), effort="low"),
                            reply("00:05", "x", (0, 0, 0, 0, 0), model="<synthetic>"), reply("00:06", "m3", (1, 1, 1, 1, 0), model="claude-haiku-5-5", effort=None)]) + "\n")
    core.refresh()
    [one] = core.usage()["sessions"]
    assert sorted(one["main"]) == [["2026-01-01", "claude-haiku-5-5", "", 1, 1, 1, 1, 1, 0], ["2026-01-01", "claude-opus-5-6", "high", 1, 1, 10, 100, 50, 20],
                                   ["2026-01-01", "claude-opus-5-6", "low", 1, 2, 0, 110, 7, 0]]
    assert core.usage()["models"] == ["claude-opus-5-6", "claude-haiku-5-5"]


@pytest.mark.parametrize("bad", ['{"type":"assistant","message":{"usage":[]}}', '{"type":"assistant","message":null,"usage":1}', '{"type":"assistant","usage"'])
def test_odd_lines_are_skipped(home, bad):
    write(home, "s1.jsonl", [bad, reply("00:02", "m1", (1, 2, 3, 4, 0))])
    assert core_for(home).usage()["sessions"][0]["main"] == [["2026-01-01", "claude-opus-5-6", "high", 1, 1, 2, 3, 4, 0]]


def test_copied_history_is_counted_in_the_original_only(home, monkeypatch):
    """分叉出的会话开头是从原会话复制来的，总量里只算一次。"""
    old = [reply("00:01", "m1", (1, 1, 1, 1, 0)), reply("00:02", "m2", (2, 2, 2, 2, 0))]
    write(home, "s1.jsonl", [*old, reply("00:03", "m3", (5, 5, 5, 5, 0))], 1000)
    path = write(home, "s2.jsonl", [*old, reply("00:04", "m4", (9, 9, 9, 9, 0))], 2000)
    core = core_for(home)
    rows = {s["id"]: s["main"] for s in core.usage()["sessions"]}
    assert rows == {"s1": [["2026-01-01", "claude-opus-5-6", "high", 3, 8, 8, 8, 8, 0]], "s2": [["2026-01-01", "claude-opus-5-6", "high", 1, 9, 9, 9, 9, 0]]}
    with path.open("a", encoding="utf-8") as fh:
        fh.write(reply("00:05", "m5", (1, 1, 1, 1, 0)) + "\n")
    core.refresh()
    monkeypatch.setattr(sessions, "replies_in", lambda p: pytest.fail("共有的部分已经确定，不必重读"))
    assert {s["id"]: s["main"][0][3] for s in core.usage()["sessions"]} == {"s1": 3, "s2": 2}


def test_usage_of_one_session_lists_each_agent(home, team):  # noqa: F811
    with (team / "agent-a1.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(reply("00:01", "m1", (1, 2, 3, 4, 1)) + "\n")
    with (team.parent.with_suffix(".jsonl")).open("a", encoding="utf-8") as fh:
        fh.write(reply("00:02", "m2", (10, 20, 30, 40, 0), effort="xhigh") + "\n")
    core = core_for(home)
    agents = {a["id"]: a for a in core.usage("sid-9")["agents"]}
    assert set(agents) == {"main", "a1", "b2", "c3"} and not agents["b2"]["rows"]
    assert (agents["a1"]["title"], agents["a1"]["level"], agents["a1"]["rows"]) == ("甲", 1, [["2026-01-01", "claude-opus-5-6", "high", 1, 1, 2, 3, 4, 1]])
    assert agents["main"]["rows"] == [["2026-01-01", "claude-opus-5-6", "xhigh", 1, 10, 20, 30, 40, 0]]
    [whole] = core.usage()["sessions"]
    assert (whole["main"], whole["agents"], whole["subs"], whole["listed"]) == (agents["main"]["rows"], agents["a1"]["rows"], 1, True)
    assert core.usage("没有这个会话")["agents"] == []


# ---------------- GPT 和 Gemini ----------------


def codex_total(read, fresh, out, think=0):
    return {"input_tokens": read + fresh, "cached_input_tokens": read, "output_tokens": out, "reasoning_output_tokens": think}


def codex_events(conversation, total):
    return [{"type": "thread.started", "thread_id": conversation}, *([{"type": "turn.completed", "usage": total}] if total else [])]


def codex_file(home, conversation, *events):
    """Codex 自己的会话文件；events 是 (时间, 类型, 内容)。"""
    path = home / "codex-home" / "sessions" / "2026" / "01" / "01" / f"rollout-2026-01-01T00-00-00-{conversation}.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("\n".join(json.dumps({"timestamp": f"2026-01-01T{at}Z", "type": kind, "payload": body}) for at, kind, body in events), encoding="utf-8")


def token_count(at, total):
    return at, "event_msg", {"type": "token_count", "info": {"total_token_usage": total}}


def calls_of(core, agent):
    """每次调用的 [新输入, 写缓存, 读缓存, 输出, 思考, 完成, 没有用量]，按编号排列。"""
    [disc] = [d for d in core.discussions.values() if any(core.jobs[k]["agent"] == agent for k in d["jobs"])]
    return [c["rows"][0][4:11] for c in core.usage(disc["id"])["calls"] if c["agent"] == agent]


def test_continued_threads_count_only_what_they_added(home, make_job):
    """两边记下的都是整个对话的累计值。"""
    argv = ["codex", "exec", "-m", "gpt-6.3-astra", "-c", 'model_reasoning_effort="high"', "-"]
    make_job("codex", "j1", codex_events("c1", codex_total(100, 10, 5, 2)), argv=argv, created="2026-01-01T00:00:00+00:00")
    make_job("codex", "j2", codex_events("c1", codex_total(300, 30, 9, 3)), argv=argv, session_ref="c1", created="2026-01-01T01:00:00+00:00", finished="2026-01-01T01:01:00+00:00")
    for i, (fresh, read, out) in enumerate([(7, 70, 3), (9, 90, 8)]):
        make_job("agy", f"g{i}", [{"event": "result", "result": {"conversation_id": "a1", "status": "SUCCESS", "response": "好", "usage": {"input_tokens": fresh, "cache_read_tokens": read, "output_tokens": out, "thinking_tokens": 1, "total_tokens": fresh + out}}}],
                 argv=["agy", "--model=gemini-4-neon-high", "--print=问题"], created=f"2026-01-01T0{i}:00:00+00:00", **({"session_ref": "a1"} if i else {}))
    core = core_for(home)
    assert calls_of(core, "codex") == [[10, 0, 100, 5, 2, 1, 0], [20, 0, 200, 4, 1, 1, 0]]
    assert calls_of(core, "agy") == [[7, 0, 70, 3, 1, 1, 0], [2, 0, 20, 5, 0, 1, 0]]
    whole = core.usage()
    assert whole["outside"] == {"codex": ["gpt-6.3-astra"], "agy": ["gemini-4-neon"]}
    totals = {agent: [row[1:9] for c in whole["calls"] for row in c[agent]] for agent in ("codex", "agy")}
    assert totals == {"codex": [["gpt-6.3-astra", "high", 2, 30, 0, 300, 9, 3]], "agy": [["gemini-4-neon", "high", 2, 9, 0, 90, 8, 1]]}


def test_missing_parts_come_from_the_codex_session_file(home, make_job):
    """没有指定模型的、失败后没有记下用量的、更早的部分没有任务记录的，用 Codex 的会话文件补上。"""
    turn = {"model": "gpt-6.2-sol", "effort": "xhigh"}
    codex_file(home, "c1", ("00:00:01", "turn_context", {"model": "gpt-old", "effort": "low"}), token_count("00:00:30", codex_total(100, 10, 5)),
               ("01:00:01", "turn_context", turn), token_count("01:00:30", codex_total(150, 15, 6)), ("02:00:00", "turn_context", {"model": "gpt-new", "effort": "low"}), token_count("02:00:30", codex_total(900, 90, 60)))
    make_job("codex", "j2", codex_events("c1", None), session_ref="c1", exit_code=1, created="2026-01-01T01:00:00+00:00", finished="2026-01-01T01:01:00+00:00")
    core = core_for(home)
    [job] = core.jobs.values()
    assert (job["model"], job["effort"]) == ("gpt-6.2-sol", "xhigh")
    assert calls_of(core, "codex") == [[5, 0, 50, 1, 0, 0, 0]]


def test_unknown_usage_is_reported_as_unknown(home, make_job):
    """不知道之前用了多少时，不把整个对话的累计值算给这一次；下一次起可以算。"""
    make_job("codex", "j1", codex_events("c9", codex_total(100, 10, 5)), session_ref="c9")
    make_job("codex", "j2", codex_events("c9", codex_total(130, 14, 6)), session_ref="c9", created="2026-01-01T01:00:00+00:00", finished="2026-01-01T01:01:00+00:00")
    make_job("codex", "j3", codex_events("../c9", None), created="2026-01-01T02:00:00+00:00", exit_code=1)
    assert calls_of(core_for(home), "codex") == [[0, 0, 0, 0, 0, 1, 1], [4, 0, 30, 1, 0, 1, 0], [0, 0, 0, 0, 0, 0, 1]]


@pytest.mark.parametrize(("name", "expected"), [("gemini-4-neon-high", ("gemini-4-neon", "high")), ("Gemini 4 Neon (Low)", ("Gemini 4 Neon", "low")), ("claude-opus-5-6", ("claude-opus-5-6", None)), (None, (None, None))])
def test_effort_at_the_end_of_a_gemini_name(name, expected):
    job = jobs.new_job("k", "agy-cli-mcp", "agy", "k")
    jobs.set_model(job, name)
    assert (job["model"], job["effort"]) == expected


def test_only_calls_made_by_claude_are_counted(home, make_job):
    """用户在本程序里接着问的不计入，但它让对话的累计值变大，之后 Claude 再续谈时要减掉。"""
    viewer = {"viewer": {"discussion": "d", "prompt": "用户问"}}
    for i, (total, extra) in enumerate([(codex_total(100, 10, 5), {}), (codex_total(500, 50, 25), viewer), (codex_total(600, 65, 26), {})]):
        make_job("codex", f"j{i}", codex_events("c1", total), created=f"2026-01-01T0{i}:00:00+00:00", finished=f"2026-01-01T0{i}:01:00+00:00", **extra, **({"session_ref": "c1"} if i else {}))
    core = core_for(home)
    rows = [row for c in core.usage()["calls"] for row in c["codex"]]
    assert [sum(col) for col in zip(*(r[3:8] for r in rows), strict=True)] == [2, 25, 0, 200, 6]


@pytest.mark.parametrize("stamp", ["0001-01-01T00:00:00Z", "1960-05-01T00:00:00Z", "9999-12-31T23:59:59Z"])
def test_impossible_times_do_not_break_the_page(home, make_job, stamp):
    odd = json.loads(reply("00:03", "m2", (9, 9, 9, 9, 0))) | {"timestamp": stamp}
    write(home, "s1.jsonl", [line("user", "00:01", "你好"), reply("00:02", "m1", (1, 2, 3, 4, 0)), json.dumps(odd, separators=(",", ":"))])
    make_job("codex", "j1", codex_events("c1", codex_total(100, 10, 5)), created=stamp)
    make_job("codex", "j2", codex_events("c2", codex_total(100, 10, 5)))
    core = core_for(home)
    assert "s1" in core.discussions
    whole = core.usage()
    assert [s["main"] for s in whole["sessions"]] == [[["2026-01-01", "claude-opus-5-6", "high", 1, 1, 2, 3, 4, 0]]]
    assert sum(r[3] for c in whole["calls"] for r in c["codex"]) == 1


def test_compressed_codex_files_are_read(home, make_job):
    """Codex 会把较早的会话压缩成 .jsonl.zst；损坏的当作没有。"""
    codex_file(home, "c1", ("00:00:01", "turn_context", {"model": "gpt-6.2-sol", "effort": "high"}), token_count("00:00:30", codex_total(100, 10, 5)))
    [plain] = (home / "codex-home").rglob("*.jsonl")
    plain.with_name(plain.name + ".zst").write_bytes(zstandard.compress(plain.read_bytes()))
    plain.with_name(plain.name.replace("c1", "c2") + ".zst").write_bytes(b"broken")
    plain.unlink()
    make_job("codex", "j1", codex_events("c1", None))
    make_job("codex", "j2", codex_events("c2", None))
    core = core_for(home)
    assert [(core.jobs[k]["model"], core.jobs[k]["effort"]) for k in sorted(core.jobs)] == [("gpt-6.2-sol", "high"), (None, None)]
    assert calls_of(core, "codex") == [[10, 0, 100, 5, 0, 1, 0], [0, 0, 0, 0, 0, 1, 1]]


def test_codex_files_are_listed_once_for_all_conversations(home, make_job, monkeypatch):
    for i in range(5):
        make_job("codex", f"j{i}", codex_events(f"c{i}", None))
    codex_file(home, "c3", ("00:00:01", "turn_context", {"model": "gpt-6.2-sol", "effort": "high"}))
    listed, glob = [], type(home).glob
    monkeypatch.setattr(jobs, "_codex_files", (None, 0.0, {}))

    def counted(self, pattern, **kwargs):
        if self == home / "codex-home" / "sessions":
            listed.append(pattern)
        return glob(self, pattern, **kwargs)

    monkeypatch.setattr(type(home), "glob", counted)
    core = core_for(home)
    assert [core.jobs[k]["model"] for k in sorted(core.jobs)] == [None, None, None, "gpt-6.2-sol", None]
    assert len(listed) == 1
