"""把对话和架构图导出成文件：对话为 Markdown，架构图为网页或 Markdown 清单。"""

from __future__ import annotations

import html
import json
import os
import re
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .sessions import PASSED

if TYPE_CHECKING:
    from .core import Core

NAMES = {"codex": "GPT", "agy": "Gemini"}
TEXT = {  # (中文, 英文)
    "session": ("会话", "Session"), "folder": ("目录", "Folder"), "place": ("位置", "Position"), "main": ("主会话", "Main session"),
    "level": ("第 {n} 层", "level {n}"), "model": ("模型", "Model"), "span": ("时间", "Time"), "status": ("状态", "Status"),
    "record": ("原始记录", "Raw record"), "saved": ("导出时间", "Exported"), "scope": ("导出内容", "Contents"),
    "full": ("全部过程，含思考、命令和输出", "Everything, including reasoning, commands and output"), "talk": ("只有发言", "Messages only"),
    "all": ("全部过程", "full"), "said": ("发言", "messages"), "with": ("只有与 {who} 的往来", "Only the exchange with {who}"), "near": ("只有与 GPT、Gemini 讨论相关的内容", "Only content related to the GPT and Gemini discussion"),
    "subs": ("子代理", "subagents"), "sub": ("子代理", "subagent"), "you": ("你", "You"), "blank": ("有 {n} 段思考在原始记录里没有保存正文", "{n} reasoning steps have no text in the raw record"),
    "made": ("生成或修改的文件", "Files created or changed"), "input": ("输入", "Input"), "output": ("输出", "Output"),
    "reasoning": ("思考", "Reasoning"), "failed": ("失败", "failed"), "handed": ("交回的内容", "Handed back"), "followup": ("补充说明", "follow-up"),
    "report": ("交回的内容", "handed back"), "note": ("消息", "message"), "trio": ("三方讨论", "Three-way discussion"), "exchange": ("讨论", "discussion"), "round": ("第 {n} 轮", "Round {n}"), "steps": ("处理过程", "Steps"),
    "clipped": ("GPT、Gemini 的单条命令输出最多保留 6000 个字符，完整内容在各自的原始记录里", "Output of a single GPT or Gemini command is kept up to 6000 characters; the raw records have the rest"),
    "structured": ("结构化结果", "Structured output"), "noReply": ("没有回复内容", "No reply"), "calls": ("{n} 次调用", "{n} calls"),
    "running": ("进行中", "running"), "completed": ("完成", "done"), "lost": ("中断", "interrupted"), "cancelled": ("已取消", "cancelled"), "timed_out": ("超时", "timed out"),
    "paren": ("（{x}）", " ({x})"), "tree": ("架构图", "Agent tree"), "count": ("子代理", "Subagents"), "total": ("共 {n} 个", "{n} in total"), "each": ("{level} {n} 个", "{level}: {n}"),
    "bosses": ("派过下级的有 {n} 个", "{n} started others"), "who": ("谁派出了谁", "Who started whom"), "by": ("派出者", "Started by"), "at": ("层", "Level"),
    "gave": ("派出数", "Started"), "whom": ("派出的子代理", "Subagents"), "list": ("全部子代理", "All subagents"),
    "order": ("缩进表示由谁派出，序号是整场会话里第几个派出", "Indentation shows who started each one; numbers are the order in the whole session"),
    "orphans": ("上级记录不存在", "Parent record missing"), "gives": ("派出 {n} 个", "started {n}"), "task": ("收到的任务", "Task"), "shots": ("附 {n} 张图片", "{n} image(s) attached"),
}
_FENCE = re.compile(r"( {0,3}(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)*)(`{3,}|~{3,})(.*)")
_OPEN_HTML = re.compile(r"^( {0,3})<(?=[!?]|(?:script|pre|style|textarea)(?:[\s>]|$))", re.IGNORECASE)
_RESERVED = re.compile(r"(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)", re.IGNORECASE)


class Missing(Exception):
    """要导出的记录已经不存在。"""


def words(lang: str) -> Callable[..., str]:
    return lambda key, **values: TEXT[key][lang == "en"].format(**values)


def stamp(at: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at)) if at else ""


def duration(start: float | None, end: float | None) -> str:
    if not start or not end:
        return ""
    s = max(0, round(end - start))
    return f"{s}s" if s < 60 else f"{s // 60}m{s % 60:02}s" if s < 3600 else f"{s // 3600}h{s % 3600 // 60:02}m"


def one_line(text: Any) -> str:
    """放进标题、列表和表格里的一行文字：合并空白，并让里面的标记符号照原样显示。"""
    return re.sub(r"([\\`*\[\]<|])", r"\\\1", " ".join(str(text or "").split()))


def path_text(path: str | None) -> str:
    """路径写成行内代码，反斜杠照原样显示，方便复制。"""
    fence = "``" if "`" in (path or "") else "`"
    return f"{fence}{path}{fence}" if path else ""


def block(text: str, kind: str = "") -> str:
    """代码块。围栏比内容里最长的一串反引号还长，内容不会把它提前结束。"""
    fence = "`" * max(3, 1 + max((len(m) for m in re.findall(r"`+", text)), default=0))
    return f"{fence}{kind}\n{text.rstrip()}\n{fence}\n\n"


def shots(e: dict[str, Any], t: Callable[..., str]) -> str:
    return f"*{t('shots', n=len(e['shots']))}*\n\n" if e.get("shots") else ""


def body(text: str) -> str:
    """一段正文，照原样写出，但不让它影响后面的内容：没结束的代码块补上结尾；代码块以外，会一直延续下去的 HTML 开头前面加反斜杠。"""
    out, fence, listed = [], "", False
    for line in text.strip().splitlines():
        if fence:
            end = line.strip()
            if len(end) >= len(fence) and not end.strip(fence[0]) and (listed or len(line) - len(line.lstrip(" ")) < 4):
                fence = ""
        elif (m := _FENCE.match(line)) and (m[2][0] == "~" or "`" not in m[3]):
            fence, listed = m[2], bool(m[1].strip())
        else:
            line = _OPEN_HTML.sub(r"\1\\<", line)
        out.append(line)
    # 列表里的代码块随列表一起结束，不用补
    return "\n".join(out) + (f"\n{fence}" if fence and not listed else "") + "\n\n"


def head(title: str, rows: Iterable[tuple[str, Any]]) -> str:
    return f"# {one_line(title)}\n\n" + "".join(f"- {name}：{value}\n" if ord(name[0]) > 127 else f"- {name}: {value}\n" for name, value in rows if value) + "\n"


def file_list(made: list[dict[str, Any]] | None, t: Callable[..., str]) -> str:
    return f"**{t('made')}**\n\n" + "".join(f"- {path_text(f['path'])}\n" for f in made) + "\n" if made else ""


def tool(name: str, step: dict[str, Any], at: float | None, t: Callable[..., str]) -> str:
    """一次工具调用和它的输入输出。"""
    out = f"**{one_line(name)}**" + (t("paren", x=t("failed")) if step.get("ok") is False else "") + (f" · {stamp(at)}" if at else "") + "\n\n"
    for key in ("input", "output"):
        if (step.get(key) or "").strip():
            out += f"{t(key)}\n\n" + block(step[key])
    return out


# ---------------- 一个代理的完整对话 ----------------


def agent(core: Core, disc: str, who: str, steps: bool, lang: str) -> tuple[str, Iterator[str]]:
    """主会话（who 为 main）或一个子代理的对话。返回文件名主体和逐段生成的内容。"""
    r, t = core.agent_transcript(disc, who), words(lang)
    if r.get("missing"):
        raise Missing(who)
    titles = {a["id"]: a for a in core.subagents(disc)["agents"]}
    info, session, step = r["info"], core.discussions[disc]["title"], core.stepper(disc, who)
    main = who == "main"
    title = session if main else info["title"] or t("sub")
    chain = [t("main")] + [c["title"] for c in r["chain"] if c["id"] != "main"]
    above = chain[-1] if r["chain"] and r["chain"][-1]["id"] != "main" else "Claude"

    def name(aid: str | None) -> str:
        a = titles.get(aid or "")
        return one_line(a["title"]) + t("paren", x=t("level", n=a["level"] + 1)) if a else one_line(aid)

    def render() -> Iterator[str]:
        rows = [("session", one_line(session)), ("place", " › ".join(map(one_line, [*chain, *([] if main else [title])])) + t("paren", x=t("level", n=info["level"] + 1)))]
        if not main:
            rows += [("model", " · ".join(x for x in (info["model"], info["effort"], info["kind"]) if x)), ("status", t(info["status"])),
                     ("span", " ～ ".join(x for x in (stamp(info["created"]), stamp(info["finished"])) if x)
                      + (t("paren", x=took) if (took := duration(info["created"], info["finished"])) else ""))]
        rows += [("folder", path_text(r["cwd"])), ("record", path_text(r["path"])), ("saved", stamp(time.time())), ("scope", t("full" if steps else "talk"))]
        yield head(title, [(t(k), v) for k, v in rows])
        if steps and r["blank"]:
            yield f"> {t('blank', n=r['blank'])}\n\n"
        yield file_list(r["made"], t)
        me = "Claude" if main else one_line(title)
        for it in r["items"]:
            kind, at = it["type"], it["at"]
            if kind in ("reasoning", "hook") or kind == "tool" and not it.get("agent"):
                if not steps:
                    continue
                if kind == "reasoning":
                    yield f"**{t('reasoning')}** · {stamp(at)}\n\n" + body(it["text"])
                else:
                    yield tool(("Hook · " if kind == "hook" else "") + it["name"], step(it["id"]) or it, at, t)
                continue
            other, extra = name(it.get("agent")), ""
            if kind == "task":
                line = t("you") if main else f"{one_line(above)} → {me}"
            elif kind == "message":
                line = me
            elif kind == "handback":
                line, extra = f"{me} → {one_line(above)}", t("handed")
            elif kind == "tool" or kind == "followup":
                line, extra = f"{me} → {other}", t("followup") if kind == "followup" else ""
            else:  # 下级交回，或者收到的其他消息
                sender = one_line(above) if not it.get("agent") or it["agent"] == info["parent"] else other
                line, extra = f"{sender} → {me}", t(kind)
            yield "## " + " · ".join(x for x in (line, extra, stamp(at)) if x) + "\n\n"
            yield body(it.get("prompt") or it.get("text") or it.get("title") or "") + shots(it, t)
            if kind == "tool" and it.get("reply") and not it.get("handed"):
                yield f"**{t('handed')}**\n\n" + body(core.subagent_reply(disc, it["id"])["text"] or it["reply"])
            yield file_list(it.get("made"), t)

    return f"{session}_{t('main') if main else title}_{t('all' if steps else 'said')}", render()


# ---------------- 讨论 ----------------


def talk(core: Core, disc: str, only: str, brief: bool, steps: bool, lang: str) -> tuple[str, Iterator[str]]:
    """对话页显示的内容。only 是只看与哪一方的往来，brief 是只看相关内容，与界面的筛选一致。"""
    r, t = core.timeline(disc), words(lang)
    if r.get("missing"):
        raise Missing(disc)
    info, chat = r["info"], r["info"]["kind"] == "chat"

    def wanted(e: dict[str, Any]) -> bool:
        if only:
            return e["type"] == "subagent" or e["type"] in PASSED if only == "subs" else (e.get("job") or {}).get("agent") == only
        return not brief or bool(e["near"])

    sides = {e["job"]["agent"] for e in r["entries"] if e.get("job")}
    part = (NAMES.get(only) or t("subs")) if only else t("trio" if len(sides) > 1 else "exchange") if brief else ""

    def render() -> Iterator[str]:
        scope = t("with", who=part) if only else t("near") if brief else ""
        entries = [e for e in r["entries"] if wanted(e)]
        yield head(info["title"], [(t(k), v) for k, v in (("folder", path_text(info["cwd"])), ("record", path_text(info["path"])), ("saved", stamp(time.time())), ("scope", scope))])
        if steps and any(e["type"] == "reply" for e in entries):
            yield f"> {t('clipped')}\n\n"
        batch = -1
        for e in entries:
            kind, job, extra = e["type"], e.get("job"), ""
            if kind == "request" and e["batch"] > batch and not chat:
                batch = e["batch"]
                plan = one_line(r["batches"][batch]["title"])
                yield f"## {t('round', n=batch + 1)}" + (f" · {plan}" if plan else "") + "\n\n"
            if job:
                who = NAMES[job["agent"]] + ("" if chat else f" #{job['number']}")
                line = f"{t('you') if job['mine'] else 'Claude'} → {who}" if kind == "request" else who
                if kind == "reply":
                    extra = " · ".join(x for x in (one_line(job["model"]), one_line(job["effort"]), "" if job["status"] == "completed" else t(job["status"])) if x)
            elif kind == "user":
                line = t("you")
            elif kind == "claude_file":
                yield f"**{t('made')}** · {stamp(e['at'])}\n\n- {path_text(e['path'])}\n\n"
                continue
            elif kind == "subagent":
                line = f"Claude → {t('sub')} · {one_line(e['title'])}"
            elif kind in PASSED:
                line, extra = f"Claude → {one_line(e['title'])}" if kind == "followup" else f"{one_line(e['title'])} → Claude", t(kind)
            else:
                line = "Claude" if kind == "claude" else f"{t('sub')} {one_line(e.get('title'))}"
            yield "### " + " · ".join(x for x in (line, extra, stamp(e["at"])) if x) + "\n\n"
            if kind == "reply":
                yield from reply(e, core.jobs.get(job["key"]) if steps else None, t)
                continue
            yield body(e["text"]) + shots(e, t)
            if kind == "subagent" and not e.get("handed") and (text := core.subagent_reply(disc, e["id"][2:])["text"]):
                yield f"**{t('handed')}**\n\n" + body(text)
            yield file_list(e.get("made"), t)

    return "_".join(x for x in (info["title"], part, t("steps") if steps else "") if x), render()


def reply(e: dict[str, Any], job: dict[str, Any] | None, t: Callable[..., str]) -> Iterator[str]:
    """GPT 或 Gemini 的一次回复。job 不为空时先写出处理过程。"""
    items = [i for i in job["items"] if not (i["type"] == "message" and i["text"].strip() == e["text"].strip())] if job else []
    if items:
        yield f"**{t('steps')}**\n\n"
    for it in items:
        if it["type"] == "message":
            yield body(it["text"])
        elif it["type"] == "reasoning":
            yield f"**{t('reasoning')}**\n\n" + body(it["text"])
        elif it["type"] == "file":
            yield file_list([it], t)
        else:  # 命令本身就是输入
            yield tool("shell" if it["type"] == "command" else it["title"], {**it, "input": it["title"]} if it["type"] == "command" else it, None, t)
    if items:
        yield f"**{t('output')}**\n\n"
    if e["job"]["error"] and e["job"]["status"] != "completed":
        yield block(e["job"]["error"])
    if e["text"]:
        yield body(e["text"])
    if e["structured"] is not None:
        yield f"**{t('structured')}**\n\n" + block(json.dumps(e["structured"], ensure_ascii=False, indent=2), "json")
    if not e["text"] and e["structured"] is None and not e["job"]["error"]:
        yield f"{t('noReply')}\n\n"
    yield file_list(e["made"], t)


# ---------------- 架构图 ----------------


def tree_list(core: Core, disc: str, lang: str) -> tuple[str, Iterator[str]]:
    """架构图的 Markdown 清单：先列出谁派出了谁，再用缩进列出全部子代理。"""
    team, t = core.subagents(disc)["agents"], words(lang)
    if disc not in core.discussions:
        raise Missing(disc)
    info = core.discussions[disc]
    number = {a["id"]: i for i, a in enumerate(team, 1)}
    below: dict[str, list[dict[str, Any]]] = {}
    for a in team:
        below.setdefault("" if a["orphan"] else a["parent"] or "main", []).append(a)
    label = {a["id"]: f"#{number[a['id']]} {one_line(a['title'] or a['id'])}" for a in team}

    def branch(aid: str) -> Iterator[str]:
        todo = [(a, 1) for a in reversed(below.get(aid, []))]
        while todo:
            a, depth = todo.pop()
            mine = below.get(a["id"], [])
            facts = [t("level", n=a["level"] + 1), stamp(a["created"]), (a["model"] or "").removeprefix("claude-"), a["effort"], duration(a["created"], a["finished"]),
                     t("calls", n=a["tools"]) if a["tools"] else "", *(f"{NAMES[k]} ×{a[k]}" for k in NAMES if a[k]),
                     "" if a["status"] == "completed" else t(a["status"]), t("gives", n=len(mine)) if mine else ""]
            yield f"{'  ' * depth}- **{label[a['id']]}** · " + " · ".join(str(x) for x in facts if x) + "\n"
            todo += [(x, depth + 1) for x in reversed(mine)]

    def render() -> Iterator[str]:
        levels: dict[int, int] = {}
        for a in team:
            if not a["orphan"]:
                levels[a["level"]] = levels.get(a["level"], 0) + 1
        bosses = [a for a in team if a["id"] in below]
        count = [t("total", n=len(team)), *(t("each", level=t("level", n=i + 1), n=levels[i]) for i in sorted(levels)), t("bosses", n=len(bosses))]
        yield head(f"{info['title']} · {t('tree')}", [(t(k), v) for k, v in (("folder", path_text(info["cwd"])), ("record", path_text(info["path"])), ("count", (", " if lang == "en" else "，").join(count)),
                                                                          ("saved", stamp(time.time())))])
        if bosses:
            yield f"## {t('who')}\n\n| {t('by')} | {t('at')} | {t('gave')} | {t('whom')} |\n| --- | --- | --- | --- |\n"
            for a in bosses:
                yield f"| {label[a['id']]} | {t('level', n=a['level'] + 1)} | {len(below[a['id']])} | {'<br>'.join(label[x['id']] for x in below[a['id']])} |\n"
            yield "\n"
        yield f"## {t('list')}\n\n{t('order')}\n\n- **{t('main')}** · {one_line(info['title'])}\n"
        yield from branch("main")
        if "" in below:
            yield f"- **{t('orphans')}**\n"
            yield from branch("")

    return f"{info['title']}_{t('tree')}", render()


def tree_page(core: Core, disc: str, drawn: dict[str, Any], ui: Path, lang: str) -> tuple[str, Iterator[str]]:
    """架构图网页。图由界面画好（drawn），这里配上样式、脚本，以及每个子代理收到的任务和交回的内容，合成一个独立文件。"""
    if disc not in core.discussions:
        raise Missing(disc)
    t, info = words(lang), core.discussions[disc]
    # 写进 script 标签的数据里不能出现 < 开头的标签
    data = json.dumps(core.briefs(disc), ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    parts = {"lang": "en" if lang == "en" else "zh-CN", "theme": "dark" if drawn.get("dark") else "light", "title": html.escape(f"{info['title']} · {t('tree')}"),
             "css": (ui / "style.css").read_text(encoding="utf-8"), "drawing": drawn["html"], "data": data, "folder": html.escape(info["cwd"] or ""),
             "saved": html.escape(f"{t('saved')} {stamp(time.time())}"), "text": json.dumps(drawn["text"], ensure_ascii=False).replace("<", "\\u003c")}
    page = re.sub(r"\{\{(\w+)\}\}", lambda m: parts[m[1]], (ui / "export.html").read_text(encoding="utf-8"))  # 一次替换完，内容里碰巧有同样写法也不受影响
    return f"{info['title']}_{t('tree')}", iter([page])


# ---------------- 文件 ----------------


def file_name(stem: str, ext: str) -> str:
    """能用作 Windows 文件名的名称，末尾带上导出时间。"""
    stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" .")[:100].strip(" .") or "export"
    return ("_" if _RESERVED.match(stem) else "") + f"{stem}_{time.strftime('%Y%m%d-%H%M')}{ext}"


def save(path: Path, chunks: Iterable[str]) -> None:
    """写完整后才替换目标文件；中途出错时，原来的同名文件不受影响。"""
    tmp = path.with_name(f"{os.getpid()}-{time.monotonic_ns()}.tmp")
    try:
        with open(tmp, "x", encoding="utf-8", errors="replace", newline="\n") as fh:
            fh.writelines(chunks)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def build(core: Core, request: dict[str, Any], ui: Path) -> tuple[str, Iterator[str]]:
    """按界面的请求准备导出，返回建议的文件名和内容。"""
    disc, lang, kind = request["disc"], request.get("lang") or "zh", request["kind"]
    if kind == "agent":
        stem, chunks = agent(core, disc, request["agent"], bool(request.get("steps")), lang)
    elif kind == "talk":
        stem, chunks = talk(core, disc, request.get("only") or "", bool(request.get("brief")), bool(request.get("steps")), lang)
    elif kind == "list":
        stem, chunks = tree_list(core, disc, lang)
    else:
        stem, chunks = tree_page(core, disc, request["drawn"], ui, lang)
        return file_name(stem, ".html"), chunks
    return file_name(stem, ".md"), chunks
