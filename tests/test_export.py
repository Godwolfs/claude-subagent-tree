"""导出：对话存为 Markdown，架构图存为网页或 Markdown 清单。"""

import json
import re
from types import SimpleNamespace

import pytest
from conftest import agy_events, codex_events
from test_agents import hook, team  # noqa: F401
from test_core import core_for, line, use

from claude_subagent_tree import export
from claude_subagent_tree import main as app


def made(result):
    name, chunks = result
    return name, "".join(chunks)


def test_full_agent_export_has_every_step(home, team):  # noqa: F811
    core = core_for(home)
    name, text = made(export.agent(core, "sid-9", "b2", True, "zh"))
    assert "很长" * 5000 in text  # 输出不截断
    assert "```\nls\n```" in text and "**Bash  ls**" not in text and "（失败）" in text
    assert "主会话 › 甲 › 乙（第 3 层）" in text
    assert "## 乙 → 甲 · 交回的内容" in text and "乙的结论" in text
    assert name.endswith("乙_全部过程")


def test_messages_only_leaves_out_commands_and_reasoning(home, team):  # noqa: F811
    core = core_for(home)
    full, said = (made(export.agent(core, "sid-9", "a1", steps, "zh"))[1] for steps in (True, False))
    assert "先想" in full and "有 1 段思考" in full
    assert "先想" not in said and "Write" not in said and "段思考" not in said
    for text in (full, said):
        assert "甲的结论" in text and "## 甲 → 乙（第 3 层）" in text and "细查" in text
        assert "out.md`" in text  # 产生的文件


def test_hooks_are_exported_with_the_steps(home, team):  # noqa: F811
    with (team / "agent-a1.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(hook("00:30", "hook_success", "PostToolUse:Bash", "u1", "h1", command="remind.ps1", stdout="请用中文", exitCode=0) + "\n")
    core = core_for(home)
    full, said = (made(export.agent(core, "sid-9", "a1", steps, "zh"))[1] for steps in (True, False))
    assert "**Hook · PostToolUse:Bash**" in full and "remind.ps1" in full and "请用中文" in full
    assert "Hook" not in said


def test_main_session_export(home, team):  # noqa: F811
    text = made(export.agent(core_for(home), "sid-9", "main", True, "en"))[1]
    assert "## You" in text and "请调查" in text and "## Claude → 甲 (level 2)" in text
    assert "甲的结论" in text and "（" not in text.split("请调查")[0]


def test_missing_records_are_reported(home, team):  # noqa: F811
    core = core_for(home)
    for run in (lambda: export.agent(core, "sid-9", "nobody", True, "zh"), lambda: export.talk(core, "none", "", False, False, "zh"), lambda: export.tree_list(core, "none", "zh")):
        with pytest.raises(export.Missing):
            run()


def test_talk_export_follows_the_filters(home, make_job):
    make_job("codex", "job_1", codex_events("GPT 的结论", "thread-1", {"type": "item.completed", "item": {"type": "command_execution", "command": "dir", "aggregated_output": "列表", "exit_code": 0}}),
             prompt="问 GPT", argv=["codex", "exec", "-"])
    folder = home / "claude" / "projects" / "p"
    folder.mkdir(parents=True)
    (folder / "sid-1.jsonl").write_text("\n".join([
        line("user", "00:00", "先讨论"), line("assistant", "00:01", use("t1", "mcp__codex__codex_start", {"prompt": "问 GPT"})),
        line("user", "00:02", [{"type": "tool_result", "tool_use_id": "t1", "content": '{"job_id": "job_1"}'}]),
        line("assistant", "00:03", [{"type": "text", "text": "Claude 的话"}])]) + "\n", encoding="utf-8")
    core = core_for(home)
    whole = made(export.talk(core, "sid-1", "", False, False, "zh"))[1]
    assert all(x in whole for x in ("先讨论", "Claude 的话", "Claude → GPT #1", "问 GPT", "GPT 的结论")) and "列表" not in whole
    name, only = made(export.talk(core, "sid-1", "codex", False, True, "zh"))
    assert "Claude 的话" not in only and "GPT 的结论" in only and "列表" in only and only.count("GPT 的结论") == 1
    assert "GPT" in name
    name, near = made(export.talk(core, "sid-1", "", True, False, "zh"))
    assert name.endswith("_讨论") and "GPT 的结论" in near


def test_three_way_export_has_both_sides(home, make_job):
    make_job("codex", "job_1", codex_events("GPT 的结论", "thread-1"), prompt="同一个问题", argv=["codex", "exec", "-"])
    make_job("agy", "job_2", agy_events("Gemini 的结论"), prompt="同一个问题", created="2026-01-01T00:00:02+00:00")
    folder = home / "claude" / "projects" / "p"
    folder.mkdir(parents=True)
    calls = [line("assistant", "00:01", use("t1", "mcp__codex__codex_start", {"prompt": "同一个问题"})), line("user", "00:02", [{"type": "tool_result", "tool_use_id": "t1", "content": '{"job_id": "job_1"}'}]),
             line("assistant", "00:03", use("t2", "mcp__agy__agy_start", {"prompt": "同一个问题"})), line("user", "00:04", [{"type": "tool_result", "tool_use_id": "t2", "content": '{"job_id": "job_2"}'}])]
    (folder / "sid-1.jsonl").write_text("\n".join([line("user", "00:00", "问问两边"), *calls, line("assistant", "01:30", [{"type": "text", "text": "Claude 的汇总"}])]) + "\n", encoding="utf-8")
    core = core_for(home)
    name, text = made(export.talk(core, "sid-1", "", True, False, "zh"))
    assert name.endswith("_三方讨论") and all(x in text for x in ("问问两边", "GPT 的结论", "Gemini 的结论", "Claude 的汇总"))
    only = made(export.talk(core, "sid-1", "agy", False, False, "zh"))[1]
    assert "Gemini 的结论" in only and "GPT 的结论" not in only


def test_tree_list_indents_by_parent(home, team):  # noqa: F811
    name, text = made(export.tree_list(core_for(home), "sid-9", "zh"))
    rows = re.findall(r"^( *)- \*\*(.+?)\*\*", text, re.M)
    assert rows == [("", "主会话"), ("  ", "#1 甲"), ("    ", "#2 乙"), ("", "上级记录不存在"), ("  ", "#3 丙")]
    assert "| #1 甲 | 第 2 层 | 1 | #2 乙 |" in text and "共 3 个" in text
    assert name.endswith("架构图")


def test_tree_page_is_self_contained(home, team):  # noqa: F811
    core = core_for(home)
    core.index.files[core._agent_path("sid-9", "a1")]["sub"]["task"] = "</script><b>{{css}}</b>"
    page = made(export.tree_page(core, "sid-9", {"html": "<div>{{title}}</div>", "dark": True, "text": {"sum": "</script>"}}, app.ui_dir(), "zh"))[1]
    assert 'data-theme="dark"' in page and "<div>{{title}}</div>" in page  # 内容里的占位写法不被替换
    assert page.count("</script>") == 3 and "http-equiv" in page
    data = json.loads(re.search(r'id="data">(.*?)</script>', page, re.S)[1])
    assert data["a1"] == {"task": "</script><b>{{css}}</b>", "reply": "甲的结论"} and set(data) == {"a1", "b2", "c3"}
    assert not re.search(r'(?:src|href)=|url\(|@import', page)  # 不依赖别的文件


@pytest.mark.parametrize(("text", "tail"), [("a\n```py\nx", "\n```"), ("````\n```\nx", "\n````"), ("~~~\n```", "\n~~~"), ("```\nx\n```", ""), ("用 ```a``` 表示", ""), ("```a``` 开头", ""),
                                          ("- ```bash\n  ls\n  ```", ""), ("1. ~~~\n   ls", ""), ("```\n    ```\nx", "\n```")])
def test_open_code_blocks_are_closed(text, tail):
    assert export.body(text) == text + tail + "\n\n"


@pytest.mark.parametrize("line", ["<!-- 没结束", "<script>alert(1)", "  <PRE>", "<?php", "<textarea x"])
def test_open_html_does_not_hide_what_follows(line):
    lead = line[:len(line) - len(line.lstrip())]
    assert export.body(f"前文\n{line}\n```\n{line}\n```\n<div>") == f"前文\n{lead}\\{line.lstrip()}\n```\n{line}\n```\n<div>\n\n"


@pytest.mark.parametrize(("status", "shown"), [("success", ""), ("interrupted", ""), ("error", " · 失败"), ({"code": 1}, "")])
def test_unknown_status_of_other_tools_can_be_exported(home, status, shown):
    folder = home / "claude" / "projects" / "p"
    folder.mkdir(parents=True)
    reply = json.dumps({"status": status, "response": "回答"}, ensure_ascii=False)
    (folder / "sid-1.jsonl").write_text("\n".join([line("user", "00:00", "问"), line("assistant", "00:01", use("t1", "mcp__gemini__ask", {"prompt": "问题"})),
                                                   line("user", "00:02", [{"type": "tool_result", "tool_use_id": "t1", "content": reply}])]) + "\n", encoding="utf-8")
    text = made(export.talk(core_for(home), "sid-1", "", True, False, "zh"))[1]
    assert re.search(rf"^### Gemini #1{shown} · 2026", text, re.M), text


def test_fence_is_longer_than_the_content():
    assert export.block("a ```` b").startswith("`````\n")


@pytest.mark.parametrize(("stem", "start"), [('a/b:c*?"<>|d', "a b c d_"), ("CON", "_CON_"), ("nul.x", "_nul.x_"), (" ..", "export_"), ("长" * 300, "长" * 100 + "_"), ("a\nb", "a b_")])
def test_file_names_work_on_windows(stem, start):
    assert re.fullmatch(re.escape(start) + r"\d{8}-\d{4}\.md", export.file_name(stem, ".md"))


def test_failed_save_keeps_the_old_file(tmp_path):
    def broken():
        yield "新的"
        raise OSError("读取失败")

    target = tmp_path / "a.md"
    target.write_text("旧的", encoding="utf-8")
    with pytest.raises(OSError):
        export.save(target, broken())
    assert target.read_text(encoding="utf-8") == "旧的" and [p.name for p in tmp_path.iterdir()] == ["a.md"]
    export.save(target, ["新的\n", "\ud800"])  # 不成对的代理字符不影响写入
    assert target.read_bytes() == "新的\n?".encode()


def test_api_asks_where_to_save(home, team, tmp_path):  # noqa: F811
    asked = []
    api = app.Api(core_for(home), tmp_path / "prefs.json")
    api._window = SimpleNamespace(create_file_dialog=lambda kind, **k: asked.append(k) or answer)
    request = {"kind": "agent", "disc": "sid-9", "agent": "a1", "steps": True}
    answer = None
    assert api.export(request) == {"cancelled": True}
    answer = (str(tmp_path / "结果"),)  # 没有写扩展名时补上
    assert api.export(request) == {"path": str(tmp_path / "结果.md")}
    assert "甲的结论" in (tmp_path / "结果.md").read_text(encoding="utf-8")
    assert asked[0]["save_filename"].endswith(".md") and app.webview.util.parse_file_type(asked[0]["file_types"][0])
    assert api.export(request | {"agent": "nobody"}) == {"code": "missing"} and len(asked) == 2
