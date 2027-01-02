"""对话里的图片，以及 Claude 忙碌时用户发来的消息。"""

import json

import pytest
from test_core import core_for, line

from claude_subagent_tree import export, files

PNG = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "iVBORw0KGgo="}}


def queued(clock, prompt, kind="human"):
    return json.dumps({"type": "attachment", "timestamp": f"2026-01-01T00:{clock}Z", "attachment": {
        "type": "queued_command", "prompt": prompt, "commandMode": "prompt", "origin": {"kind": kind}}}, ensure_ascii=False, separators=(",", ":"))


@pytest.fixture
def talk(home):
    main = home / "claude" / "projects" / "p" / "sid-7.jsonl"
    main.parent.mkdir(parents=True)
    main.write_text("\n".join([
        line("user", "00:01", [PNG, {"type": "text", "text": "看这张图"}]), line("user", "00:02", [PNG, PNG]),
        line("assistant", "00:03", [{"type": "text", "text": "好"}]),
        queued("00:04", "忙碌时补充"), queued("00:05", [{"type": "text", "text": "再看"}, PNG]), queued("00:06", "后台任务结束", "task-notification"),
    ]) + "\n", encoding="utf-8")
    return core_for(home), str(main)


def test_pasted_images_and_queued_messages_are_shown(talk):
    core, path = talk
    said = [e for e in core.timeline("sid-7")["entries"] if e["type"] == "user"]
    assert [(e["text"], len(e.get("shots", []))) for e in said] == [("看这张图", 1), ("[Image]", 2), ("忙碌时补充", 0), ("再看", 1)]
    steps = [i for i in core.agent_transcript("sid-7", "main")["items"] if i["type"] == "task"]
    assert [(i["text"], i.get("shots")) for i in steps] == [(e["text"], e.get("shots")) for e in said]
    for e in said:
        for shot in e.get("shots", []):
            assert core.pasted(*shot) == "data:image/png;base64,iVBORw0KGgo="


def test_pasted_reads_only_images_in_known_records(talk, tmp_path):
    core, path = talk
    other = tmp_path / "other.jsonl"
    other.write_text(line("user", "00:01", [PNG]) + "\n", encoding="utf-8")
    assert core.pasted(str(other), 0, 0) is None
    assert core.pasted(path, 0, 1) is None  # 第二块是文字
    assert core.pasted(path, 0, 9) is None and core.pasted(path, 5, 0) is None


def test_export_mentions_pasted_images(talk):
    text = "".join(export.talk(talk[0], "sid-7", "", False, False, "zh")[1])
    assert text.count("附 1 张图片") == 2 and text.count("附 2 张图片") == 1


def test_pictures_lists_only_usable_images(tmp_path):
    (tmp_path / "图 1.png").write_bytes(b"x")
    (tmp_path / "flow.SVG").write_text("<svg/>", encoding="utf-8")
    (tmp_path / "empty.png").touch()
    (tmp_path / "notes.md").write_text("x", encoding="utf-8")
    (tmp_path / "folder.png").mkdir()
    names = ["图 1.png", "flow.SVG", "empty.png", "notes.md", "folder.png", "missing.png"]
    found = files.pictures([str(tmp_path / n) for n in names] + ["图 1.png", r"\\server\share\a.png"])
    assert sorted(found) == sorted(str(tmp_path / n) for n in names[:2]) and all(found.values())
