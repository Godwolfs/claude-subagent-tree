"""把任务记录和 Claude 会话合并成“讨论”，供界面使用。"""

from __future__ import annotations

import contextlib
import hashlib
import itertools
import json
import os
import sys
import threading
import time
import uuid
import zlib
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable, Iterator
from datetime import date
from pathlib import Path
from typing import Any

from . import agents, files, rules, runner, sessions
from .jobs import JobStore, epoch, spent, summary

INFER_WINDOW = 3600  # 任务创建后多少秒内在会话里首次出现编号，才推断为该会话派出


def folder_name(path: str | None) -> str:
    full = os.path.normpath(path) if path else "?"
    return os.path.basename(full) or full  # 磁盘根目录没有名称，直接用路径


class Core:
    def __init__(self, store: JobStore | None = None, index: sessions.SessionIndex | None = None) -> None:
        self.store = store or JobStore()
        self.index = index or sessions.SessionIndex()
        self.jobs: dict[str, dict[str, Any]] = {}
        self.discussions: dict[str, dict[str, Any]] = {}
        self.version = ""
        self._shown: tuple[dict[str, Any], dict[str, Any], str] = ({}, {}, "")  # 上面三项的同一次结果，列表从这里取
        self.viewing: str | None = None  # 界面正在显示的讨论
        self._readers: dict[tuple[str, str], Any] = {}  # 最近用过的读取器，再次打开时只读新增部分
        self._asked = 0.0  # 界面最近一次打开内容的时间
        self._lock = threading.Lock()
        self._readers_lock = threading.Lock()
        self._overlaps: dict[str, dict[str, Any]] = {}  # 第一条回复的编号 -> 几份记录共有的用量，见 _copied
        self._names: dict[str, tuple[str, int]] = {}  # 没有标题的会话记录 -> (用户说的第一句话, 查找时的记录大小)
        self._spans: dict[str, tuple[int, float | None, float | None]] = {}  # 会话记录 -> (读到的位置, 最早时间, 最晚时间)

    # ---------------- 汇总 ----------------

    def follow(self) -> bool:
        """读入正在显示的会话和它的子代理的新内容；有变化时返回 True。只查这一场，所以可以查得很勤。"""
        disc = self.discussions.get(self.viewing or "")
        return bool(disc and disc["path"] and self.index.ready and self.index.refresh(disc["path"]))

    def refresh(self, scan: bool = True) -> None:
        if scan:
            self.index.refresh(tick=self._regroup)
        self._regroup()

    def _regroup(self) -> None:
        with self._lock:
            jobs = dict(self.store.refresh())
            discussions = self._group(jobs)
            digest = hashlib.sha1(json.dumps(
                [[d["id"], d["title"], d["last"], d["rev"], d["live"]] for d in discussions.values()] + [self.index.ready],
                ensure_ascii=False).encode(errors="surrogatepass")).hexdigest()
            self.jobs, self.discussions, self.version = self._shown = jobs, discussions, digest

    def _group(self, jobs: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        by_id: dict[str, str] = {}
        by_prompt: dict[str, list[str]] = {}
        for key, job in jobs.items():
            by_id[job["id"]] = key
            by_prompt.setdefault(job["prompt"].strip(), []).append(key)
        found: dict[str, dict[str, Any]] = {}
        linked: set[str] = set()

        def discussion(path: str) -> dict[str, Any]:
            sid, main = sessions.session_of(path)
            if sid not in found:
                rec = self.index.files.get(main) or self.index.files[path]
                found[sid] = {"id": sid, "kind": "session", "path": main, "title": rec["title"] or rec["auto_title"] or "",
                              "cwd": rec["cwd"], "project": folder_name(rec["cwd"]), "jobs": [], "inferred": [], "subs": [], "agents": []}
            return found[sid]

        index_files = self.index.files
        for path, rec in index_files.items():
            if rec["sub"] is not None:
                discussion(path)["agents"].append(path)
            for use_id, launch in list(rec["launches"].items()):
                disc = discussion(path)
                key = by_id.get(launch["job_id"] or "")
                if key is None:
                    # 旧版 MCP 同步调用时不返回任务编号，用相同提示词和相近时间对应
                    at = epoch(launch["at"]) or 0
                    key = next((k for k in by_prompt.get(launch["prompt"].strip(), [])
                                if abs((epoch(jobs[k]["created"]) or 0) - at) < 120), None)
                if key is None:
                    job = sessions.transcript_job(disc["id"], use_id, launch, rec)
                    key = job["key"]
                    jobs[key] = job
                linked.add(key)
                if key not in disc["jobs"]:
                    disc["jobs"].append(key)
                if path != disc["path"] and path not in disc["subs"]:
                    disc["subs"].append(path)
        # 在 APP 里发起的消息记着自己属于哪场讨论
        for key, job in jobs.items():
            target = job["viewer"]
            if not target or key in linked:
                continue
            if target not in found:
                rec = next(((p, r) for p, r in index_files.items() if sessions.session_of(p) == (target, p)), None)
                if rec:
                    discussion(rec[0])
                elif target.startswith("dir:"):
                    continue  # 按工作目录归类的讨论，留给后面处理
                else:
                    found[target] = {"id": target, "kind": "chat", "path": None, "title": "", "cwd": job["cwd"],
                                     "project": folder_name(job["cwd"]), "jobs": [], "inferred": [], "subs": [], "agents": []}
            found[target]["jobs"].append(key)
            linked.add(key)
        # 由脚本派出的任务没有 MCP 调用记录，按编号最早出现在哪个会话来推断
        loose = {job["id"]: (key, epoch(job["created"])) for key, job in jobs.items() if key not in linked and not job["viewer"]}
        seen: dict[str, tuple[float, str]] = {}
        for path, rec in index_files.items():
            for job_id in loose.keys() & rec["mentions"].keys():
                at, created = epoch(rec["mentions"][job_id]), loose[job_id][1]
                if at is not None and created is not None and created - 5 <= at <= created + INFER_WINDOW and (job_id not in seen or at < seen[job_id][0]):
                    seen[job_id] = (at, path)
        for job_id, (key, _) in loose.items():
            if best := seen.get(job_id):
                disc = discussion(best[1])
                disc["jobs"].append(key)
                disc["inferred"].append(key)
                linked.add(key)
        # APP 发起的排在后面，讨论的名称和目录以原有任务为准
        for key, job in sorted(jobs.items(), key=lambda kv: kv[1]["viewer"] is not None):
            if key in linked:
                continue
            cwd = os.path.normpath(job["cwd"]) if job["cwd"] else ""
            gid = job["viewer"] or "dir:" + os.path.normcase(cwd)
            disc = found.setdefault(gid, {"id": gid, "kind": "folder", "path": None, "title": "", "cwd": cwd or None,
                                          "project": folder_name(cwd), "jobs": [], "inferred": [], "subs": [], "agents": []})
            disc["jobs"].append(key)
        for path, rec in index_files.items():
            if rec["sub"] is None and self._span(path)[1]:  # 没有派过子代理、也没有找过 GPT 或 Gemini 的会话
                discussion(path)
        for disc in found.values():
            disc["jobs"].sort(key=lambda k: (epoch(jobs[k]["created"]) or 0, k))
            briefs = [index_files[p] for p in disc["agents"]]
            stamps = [epoch(jobs[k][name]) for k in disc["jobs"] for name in ("created", "finished")]
            stamps += [epoch(r["sub"]["end"]) for r in briefs] + list(self._span(disc["path"]))
            disc["created"], disc["last"] = min((t for t in stamps if t), default=0), max((t for t in stamps if t), default=0)
            disc["size"] = sum(r["size"] for r in briefs) + (index_files.get(disc["path"]) or {"size": 0})["size"]
            if not disc["title"]:
                first = jobs[disc["jobs"][0]]["prompt"][:80] if disc["kind"] != "folder" and disc["jobs"] else ""
                disc["title"] = " ".join(first.split()) or self._first_words(disc["path"]) or disc["project"]
            running = self._waiting([self._agent_info(p, r) for p, r in ((p, index_files[p]) for p in disc["agents"]) if not r["meta"].get("finished")])
            disc["live"] = [{k: a[k] for k in ("id", "title", "tools")} for a in sorted(running, key=lambda a: a["created"] or 0) if a["status"] == "running"]
            # 界面用它判断要不要重读：任务进度、子代理数量、完成数和还没读的数量，以及会话记录读到了哪里
            disc["rev"] = zlib.crc32(json.dumps([[k, jobs[k]["status"], len(jobs[k]["items"]), len(jobs[k]["final"])] for k in disc["jobs"]] + [
                len(briefs), sum(bool(r["meta"].get("finished")) for r in briefs), sum(not r["mtime"] for r in briefs), (index_files.get(disc["path"]) or {}).get("offset", 0)]).encode())
        return found

    def _span(self, path: str | None) -> tuple[float | None, float | None]:
        """会话开始和最近一次有内容的时间；记录有新增时才重新读取。"""
        rec = self.index.files.get(path or "")
        if path is None or rec is None:
            return None, None
        old = self._spans.get(path)
        if old is None or old[0] != rec["offset"]:
            first, last = sessions.time_span(path)
            old = self._spans[path] = (rec["offset"], epoch(first), epoch(last))
        return old[1], old[2]

    def _first_words(self, path: str | None) -> str:
        size = (self.index.files.get(path or "") or {}).get("size")
        if not path or size is None:
            return ""
        name, seen = self._names.get(path, ("", None))
        if not name and seen != size:  # 刚开始的会话可能还没有第一句话，记录变长后再找
            name = sessions.first_words(path)
            self._names[path] = (name, size)
        return name

    def overview(self, version: str | None = None, viewing: str | None = None) -> dict[str, Any]:
        """全部讨论的列表，与 version 相比没有变化时只返回 same。viewing 是界面正在显示的讨论。"""
        self.viewing = viewing
        jobs, discussions, now = self._shown
        if version and version == now:
            return {"same": True, "progress": self.index.progress}
        out = []
        for disc in sorted(discussions.values(), key=lambda d: -d["last"]):
            members = [jobs[k] for k in disc["jobs"]]
            out.append({k: disc[k] for k in ("id", "kind", "title", "cwd", "project", "created", "last", "size", "rev", "live")} | {
                "subs": len(disc["agents"]), "codex": sum(j["agent"] == "codex" for j in members), "agy": sum(j["agent"] == "agy" for j in members),
                "running": sum(j["status"] == "running" for j in members)})
        return {"version": now, "ready": self.index.ready, "progress": self.index.progress, "discussions": out}

    # ---------------- 单个讨论 ----------------

    def _read_events(self, path: str, who: str = "claude") -> list[dict[str, Any]]:
        try:
            return self._reader(path, who).read()
        except OSError:
            return []

    def _reader(self, path: str, who: str) -> Any:
        """取一份记录的读取器。who 为 full 时读完整对话，否则只读对话页要显示的内容。"""
        key = (path, who)
        with self._readers_lock:
            reader = self._readers.pop(key, None)
            if reader is None:
                reader = sessions.TranscriptReader(path) if who == "full" else sessions.EventReader(path, who)
            self._readers[key] = reader
            # 完整对话占内存较多，只留最近几份；对话页用的内容较小，留着供搜索
            spare = [k for k in self._readers if k[1] == "full"][:-16] + [k for k in self._readers if k[1] != "full"][:-400]
            for old in spare:
                del self._readers[old]
            return reader

    def warm(self) -> None:
        """从最近的开始先读好各场会话，点开和搜索时就不用等。用户正在打开内容时先让开。"""
        recent = sorted(self.discussions.values(), key=lambda d: -d["last"])
        for disc in recent:
            while time.monotonic() - self._asked < 1.5:
                time.sleep(0.2)
            if disc["path"]:
                start = time.monotonic()
                self._read_events(disc["path"])
                time.sleep(max(0.05, time.monotonic() - start))
        for disc in recent[:3]:
            if disc["path"]:
                with contextlib.suppress(OSError):
                    self._reader(disc["path"], "full").read()

    def timeline(self, disc_id: str) -> dict[str, Any]:
        self._asked = time.monotonic()
        jobs, discussions, _ = self._shown
        disc = discussions.get(disc_id)
        if disc is None:
            return {"missing": True}
        entries: list[dict[str, Any]] = []
        anchors: list[float] = []
        launches: list[float] = []
        plan: list[tuple[float, str]] = []
        counters: dict[str, int] = {}
        rounds: dict[str, int] = {}
        for key in disc["jobs"]:
            job = jobs[key]
            counters[job["agent"]] = counters.get(job["agent"], 0) + 1
            conv = job["conversation"]
            turn = 1
            if conv:
                turn = rounds[conv] = rounds.get(conv, 0) + 1
            created, finished = epoch(job["created"]) or 0, epoch(job["finished"])
            running = job["status"] == "running"
            base = summary(job) | {"number": counters[job["agent"]], "round": turn, "inferred": key in disc["inferred"],
                                   "created": created, "finished": finished}
            entries.append({"id": f"q:{key}", "type": "request", "at": created, "near": True, "job": base, "text": job["prompt"]})
            tools = [i for i in job["items"] if i["type"] in ("command", "tool", "file")]
            entries.append({"id": f"a:{key}", "type": "reply", "at": time.time() if running else (finished or created), "near": True,
                            "job": base, "text": job["final"], "structured": job["structured"], "steps": len(job["items"]),
                            "tools": len(tools), **self._outputs(job, created, time.time() if running else (finished or created))})
            launches.append(created)
            anchors += [created, *([finished] if finished else [])]
        if disc["path"]:
            rec = self.index.files.get(disc["path"])
            anchors += [t for t in (epoch(s) for s in (rec or {}).get("calls", [])) if t]
            subs = {rec["meta"].get("toolUseId"): (path, rec["meta"]) for path, rec in self._agent_records(disc)}
            team = {a["id"]: a for a in self.subagents(disc_id)["agents"]}
            sent: dict[str, dict[str, Any]] = {}  # 子代理编号 -> 派出它的那一条
            first = len(entries)
            for i, ev in enumerate(self._read_events(disc["path"])):
                if ev["type"] == "plan":
                    plan.append((epoch(ev["at"]) or 0, ev["text"]))
                    continue
                item = {**ev, "id": f"e:{i}", "at": epoch(ev["at"]) or 0, "near": bool(ev.get("related"))}
                if ev["type"] == "subagent":
                    path, meta = subs.get(ev["id"]) or (None, {})
                    item.update(id=f"s:{ev['id']}", model=meta.get("model") or ev["model"], effort=meta.get("effort"), final="", finished=epoch(ev["finished"]),
                                agent=sessions.agent_id(path) if path else None)
                    sent.setdefault(item["agent"], item)
                elif ev["type"] in sessions.PASSED:
                    other = team.get(ev.get("to") or ev.get("from") or "")
                    if other is None:
                        continue  # 与其他 Claude 会话之间的消息
                    item.update(agent=other["id"], title=other["title"], near=bool(sent.get(other["id"], {}).get("near")))
                entries.append(item)
            self._attach_files(disc, entries[first:])
            for path in disc["subs"]:
                title = next((meta.get("description") for p, meta in subs.values() if p == path), None)
                for i, ev in enumerate(self._read_events(path, "subclaude")):
                    if ev["type"] == "plan" or ev["type"] in sessions.PASSED:
                        continue
                    item = {**ev, "id": f"x:{Path(path).stem}:{i}", "at": epoch(ev["at"]) or 0, "near": False}
                    if ev["type"] == "subagent":  # 它再往下派出的子代理
                        child, meta = subs.get(ev["id"]) or (None, {})
                        item.update(id=f"s:{ev['id']}", model=meta.get("model") or ev["model"], effort=meta.get("effort"), agent=sessions.agent_id(child) if child else None, finished=epoch(ev["finished"]))
                    else:
                        item["title"] = title or ""
                    entries.append(item)
        if not disc["jobs"]:  # 没有与 GPT、Gemini 的往来时，不区分相关和无关
            for e in entries:
                e["near"] = True
        entries.sort(key=lambda e: e["at"])
        self._mark_near(entries, sorted(anchors), sorted(launches))
        info = {k: disc[k] for k in ("id", "kind", "title", "cwd", "project", "path")} | {"subs": len(disc["agents"])}
        batches = self._batches([jobs[k] for k in disc["jobs"]], plan)
        starts = [b["start"] for b in batches]
        owner = {key: i for i, b in enumerate(batches) for key in b["jobs"]}
        for e in entries:
            e["batch"] = owner[e["job"]["key"]] if "job" in e else bisect_right(starts, e["at"]) - 1
        return {"info": info, "entries": entries, "batches": batches}

    @staticmethod
    def _batches(jobs: list[dict[str, Any]], plan: list[tuple[float, str]]) -> list[dict[str, Any]]:
        """把任务分成轮次：派出时本轮还没有任何一方返回结果，就算同一轮（各方互相看不到对方的回答）。"""
        out: list[dict[str, Any]] = []
        first_reply = 0.0
        for job in jobs:
            created = epoch(job["created"]) or 0
            finished = epoch(job["finished"]) or float("inf")
            if not out or created >= first_reply:
                step = next((text for at, text in reversed(plan) if at <= created + 1), "")
                out.append({"start": created, "title": step, "jobs": []})
                first_reply = float("inf")
            out[-1]["jobs"].append(job["key"])
            # 几秒内就失败的任务通常会马上重派，不算本轮已有回复
            if job["final"] or job["status"] == "completed":
                first_reply = min(first_reply, finished)
        return out

    @staticmethod
    def _mark_near(entries: list[dict[str, Any]], anchors: list[float], launches: list[float]) -> None:
        """标出与 codex / agy 直接相关的发言：每次派发前、拿到结果后 Claude 的那段话，以及派发前用户的要求。"""
        def mark(kinds: tuple[str, ...], points: list[float], after: bool) -> None:
            picked = [e for e in entries if e["type"] in kinds]
            stamps = [e["at"] for e in picked]
            for point in points:
                i = bisect_right(stamps, point) - 1
                if i >= 0:
                    picked[i]["near"] = True
                j = bisect_left(stamps, point)
                if after and j < len(picked):
                    picked[j]["near"] = True

        mark(("claude",), anchors, True)
        mark(("subclaude",), anchors, True)
        mark(("user",), launches, False)

    @staticmethod
    def _outputs(job: dict[str, Any], start: float, end: float) -> dict[str, Any]:
        """一条回复对应的文件：made 是生成或改动的，refs 是只被提到的。"""
        made = [files.describe(f["path"]) | {"kind": f["kind"]} for f in job["files"]]
        known, refs = {os.path.normcase(f["path"]) for f in made}, []
        for path in files.mentioned(job["final"], job["cwd"]):
            if os.path.normcase(path) in known:
                continue
            info = files.describe(path)
            # 用命令行写出的文件没有写入记录；回复里提到且修改时间落在任务期间，就算作产出
            written = info["mtime"] is not None and start - 1 <= info["mtime"] <= end + 3
            (made if written else refs).append(info | {"kind": "changed" if written else "mentioned"})
        return {"made": made, "refs": refs}

    def job_detail(self, key: str) -> dict[str, Any]:
        job = self.jobs.get(key)
        return {k: v for k, v in job.items() if k != "prompt"} if job else {"missing": True}

    def subagent_reply(self, disc_id: str, use_id: str) -> dict[str, Any]:
        disc = self.discussions.get(disc_id)
        if not disc or not disc["path"]:
            return {"text": ""}
        path = next((p for p, rec in self._agent_records(disc) if rec["meta"].get("toolUseId") == use_id), None)
        text = sessions.last_reply(path) if path else ""
        if not text:
            text = next((e["final"] for e in self._read_events(disc["path"]) if e.get("id") == use_id), "")
        return {"text": text, "path": path}

    # ---------------- 子代理 ----------------

    def _agent_records(self, disc: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
        index = self.index.files
        return [(p, index[p]) for p in disc["agents"] if p in index]

    @staticmethod
    def _agent_info(path: str, rec: dict[str, Any]) -> dict[str, Any]:
        meta, brief = rec["meta"], rec["sub"]
        # 没有完成标记的，十分钟内还有新内容算进行中，否则算中断。记录文件会被别的程序改动修改时间，所以看最后一条内容的时间，还没有内容时才看文件
        status = "completed" if meta.get("finished") else "running" if time.time() - (epoch(brief["end"]) or rec["mtime"] / 1e9) < 600 else "lost"
        return {"id": sessions.agent_id(path), "parent": meta.get("parentAgentId"), "use_id": meta.get("toolUseId"),
                "task": brief["task"][:400], "title": meta.get("description") or " ".join(brief["task"][:80].split()), "kind": meta.get("agentType"),
                "model": meta.get("model"), "effort": meta.get("effort"), "status": status, "tools": brief["tools"],
                "created": epoch(brief["start"]), "finished": epoch(brief["end"]),
                "codex": sum(x["agent"] == "codex" for x in list(rec["launches"].values())),
                "agy": sum(x["agent"] == "agy" for x in list(rec["launches"].values()))}

    @staticmethod
    def _waiting(team: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """上级等下级交回时自己没有新内容，只要还有下级在运行，没有完成标记的上级也算进行中。"""
        by_id = {a["id"]: a for a in team}
        for a in team:
            above = by_id.get(a["parent"]) if a["status"] == "running" else None
            while above and above["status"] == "lost":
                above["status"], above = "running", by_id.get(above["parent"])
        return team

    def subagents(self, disc_id: str) -> dict[str, Any]:
        """一场会话里的全部子代理，按开始时间排列。level 是层级，主会话直接派出的为 1；上级的记录不存在时 orphan 为真。"""
        disc = self.discussions.get(disc_id)
        found = self._waiting([self._agent_info(p, rec) for p, rec in self._agent_records(disc)]) if disc else []
        known = {a["id"] for a in found}
        for a in found:
            a["orphan"] = bool(a["parent"]) and a["parent"] not in known
            if a["orphan"]:
                a["parent"] = None
        by_id = {a["id"]: a for a in found}
        for a in found:
            a["level"], seen, above = 1, {a["id"]}, a["parent"]
            while above and above not in seen:
                seen.add(above)
                a["level"], above = a["level"] + 1, by_id[above]["parent"]
        return {"agents": sorted(found, key=lambda a: a["created"] or 0)}

    def _owned(self, disc: dict[str, Any]) -> set[str]:
        """这场讨论里，有命令或写文件工具作依据、能确定是某个子代理写过的文件。"""
        return {key for _, rec in self._agent_records(disc) for key, f in list(rec["sub"]["files"].items())
                if any(kind != sessions.CLAIMED for _, kind in list(f["writes"]))}

    @staticmethod
    def _agent_files(rec: dict[str, Any], owned: set[str]) -> list[dict[str, Any]]:
        """子代理写过的文件，按时间排列；writes 是每次写入的 (时间, 方式)。只在交回内容里提到、而别人确实写过的文件不算它的。"""
        out = []
        for key, f in list(rec["sub"]["files"].items()):
            writes = [(epoch(at) or 0, kind) for at, kind in list(f["writes"])]
            if all(kind == sessions.CLAIMED for _, kind in writes) and key in owned:
                continue
            info = files.describe(f["path"])
            if not info["is_dir"]:
                writes = [(at, "changed" if kind == sessions.CLAIMED else kind) for at, kind in writes]
                out.append(info | {"kind": writes[0][1], "at": writes[-1][0], "writes": writes})
        return sorted(out, key=lambda f: f["at"])

    def _attach_files(self, disc: dict[str, Any], items: list[dict[str, Any]]) -> None:
        """把子代理产生的文件放到它交回结果的那一条下面；没有交回记录的，放到派出它的那一条下面。

        handed 表示后面另有交回记录。多次交回时，每次只列上一次交回之后产生的文件。
        """
        records = {sessions.agent_id(p): rec for p, rec in self._agent_records(disc)}
        reports: dict[str, list[dict[str, Any]]] = {}
        owned = self._owned(disc)
        for item in items:
            if item["type"] == "report":
                reports.setdefault(item["agent"], []).append(item)
        for item in items:
            agent = item.get("agent")
            if agent not in records:
                continue
            item["cwd"] = records[agent]["cwd"]  # 正文里的相对路径以子代理的目录为准
            if item["type"] not in sessions.PASSED:
                item["handed"] = agent in reports
                item["made"] = [] if item["handed"] else self._agent_files(records[agent], owned)
        for agent, mine in reports.items():
            found, since = self._agent_files(records[agent], owned), 0.0
            for item in mine:
                until = float("inf") if item is mine[-1] else item["at"]
                item["made"] = [{**f, "kind": kinds[0], "writes": None} for f in found if (kinds := [kind for at, kind in f["writes"] if since < at <= until])]
                since = until

    def pasted(self, path: str, start: int, index: int) -> str | None:
        """用户贴在消息里的图片；只读索引里有的会话记录。"""
        return sessions.pasted(path, start, index) if path in self.index.files else None

    def agent_transcript(self, disc_id: str, agent: str, size: str | None = None) -> dict[str, Any]:
        """一个子代理的完整对话，agent 为 main 时是主会话。size 是界面上次拿到的记录大小标记，没有变化时只返回 same。"""
        everyone = {a["id"]: a for a in self.subagents(disc_id)["agents"]}
        below = [a["status"] for a in everyone.values() if (a["parent"] or "main") == agent]
        path = self._agent_path(disc_id, agent)
        if path is None:
            return {"missing": True}
        if agent == "main":
            disc = self.discussions[disc_id]
            everyone["main"] = {"id": "main", "parent": None, "use_id": None, "title": disc["title"], "level": 0, "status": "completed"}
        try:
            # 正文直接读文件，产生的文件来自索引，派出的子代理另有记录；都没有变化才算没有变化
            now = f"{os.path.getsize(path)}/{(self.index.files.get(path) or {}).get('offset')}/{len(below)}/{'.'.join(str(below.count(x)) for x in ('running', 'completed'))}"
            if size == now:
                return {"same": True, "info": everyone[agent]}
            self._asked = time.monotonic()
            found = self._reader(path, "full").read()
            blank = sum(i["type"] == "reasoning" and not i["text"] for i in found)
            items = [i for i in found if (i["type"] != "reasoning" or i["text"]) and (i["type"] not in ("report", "note") or not i["from"] or i["from"] in everyone)]
        except OSError:
            return {"missing": True}
        children = {a["use_id"]: a["id"] for a in everyone.values()
                    if a["id"] != "main" and (a["parent"] or "main") == agent}
        finals = {sessions.agent_id(p): rec["sub"]["handback"] or rec["sub"]["said"] for p, rec in self._agent_records(self.discussions[disc_id])}
        made: dict[str, dict[str, Any]] = {}
        cwd = (self.index.files.get(path) or {}).get("cwd")
        for item in items:
            item["at"] = epoch(item["at"])
            if item["type"] == "tool" and item["id"] in children:
                item["agent"] = children[item["id"]]
                item["reply"] = finals[item["agent"]]
            elif item["type"] == "tool" and item.get("to") in everyone:
                item.update(type="followup", agent=item["to"])
            elif item["type"] in ("report", "note") and item["from"]:
                item["agent"] = item["from"]
            if "file" in item and item["ok"]:
                target = os.path.normpath(os.path.join(cwd or "", item["file"]["path"]))
                made.setdefault(os.path.normcase(target), files.describe(target) | {"kind": item["file"]["kind"]})
        self._attach_files(self.discussions[disc_id], items)
        if agent != "main":
            for f in self._agent_files(self.index.files[path], self._owned(self.discussions[disc_id])):
                made.setdefault(os.path.normcase(f["path"]), f)
        chain, seen, above = [], {agent}, everyone[agent]["parent"]
        while above in everyone and above not in seen:
            seen.add(above)
            chain.insert(0, {"id": above, "title": everyone[above]["title"]})
            above = everyone[above]["parent"]
        return {"info": everyone[agent], "chain": chain, "items": items, "made": list(made.values()), "path": path, "cwd": cwd, "size": now,
                "blank": blank}

    def agent_step(self, disc_id: str, agent: str, use_id: str, full: bool = False) -> dict[str, Any]:
        """取一次工具调用的输入输出。full 为假时较长的内容会截断并标上 cut。"""
        path = self._agent_path(disc_id, agent)
        if not path or not use_id:
            return {"missing": True}
        try:
            reader = self._reader(path, "full")
            reader.read()
            return reader.step(use_id, 400_000 if full else 4000) or {"missing": True}
        except OSError:
            return {"missing": True}

    def rules(self, disc_id: str | None = None) -> dict[str, Any]:
        """各级规则文件和记忆文件，按项目排列，最近用过的项目在前。给出会话时只看它所在的项目。"""
        folders: dict[str, list[str]] = {}
        for path, rec in sorted(self.index.files.items(), key=lambda x: -x[1]["mtime"]):
            if rec["sub"] is None:
                known = folders.setdefault(Path(path).parent.name, [])
                if rec["cwd"] and rec["cwd"] not in known:
                    known.append(rec["cwd"])
        for folder in sorted(self.index.root.glob("*/memory")):  # 会话已经删除、只剩记忆的项目
            folders.setdefault(folder.parent.name, [])
        if disc_id:
            disc = self._shown[1].get(disc_id) or {}
            name, cwd = Path(disc["path"]).parent.name if disc.get("path") else "", disc.get("cwd")
            folders = {name: sorted(folders.get(name, []), key=lambda c: c != cwd)} if name else {}
        return rules.collect(self.index.root, folders)

    def _copied(self) -> dict[str, dict[str, list[int]]]:
        """恢复或分叉会话时，新记录的开头是从旧记录复制来的。返回各份记录里复制来的用量，算总数时要扣掉。

        复制来的部分和原来的编号相同，所以第一条回复相同的几份记录才需要比较。
        """
        groups: dict[str, list[tuple[str, dict[str, Any]]]] = {}
        for path, rec in list(self.index.files.items()):
            if first := rec["counted"].get("first"):
                groups.setdefault(first, []).append((path, rec))
        out: dict[str, dict[str, list[int]]] = {}
        for first, group in groups.items():
            if len(group) < 2:
                continue
            group.sort(key=lambda x: x[1]["mtime"])  # 最早停下的当作原来的
            size = {path: sum(n[0] for n in rec["usage"].values()) for path, rec in group}
            known = self._overlaps.get(first)
            # 两边都有了自己的新内容之后，共有的部分不会再变，不必重读
            if known is None or known["paths"] != set(size) or any(size[p] != n and known["shared"].get(p, 0) >= n for p, n in known["size"].items()):
                seen: set[str] = set()
                extra: dict[str, dict[str, list[int]]] = {}
                shared: dict[str, int] = {}
                try:
                    replies = {path: sessions.replies_in(path) for path in size}
                except OSError:
                    continue
                for path, found in replies.items():
                    for reply, (key, counts) in found.items():
                        if reply in seen:
                            sessions.add_usage(extra.setdefault(path, {}), key, counts)
                    seen |= found.keys()
                    shared[path] = max((len(found.keys() & other.keys()) for p, other in replies.items() if p != path), default=0)
                known = self._overlaps[first] = {"paths": set(size), "size": size, "shared": shared, "extra": extra}
            out.update(known["extra"])
        return out

    @staticmethod
    def _usage_rows(rec: dict[str, Any], copied: dict[str, list[int]]) -> list[list[Any]]:
        usage = dict(rec["usage"])
        for key, counts in copied.items():
            sessions.add_usage(usage, key, counts, -1)
        return [[*key.split("|", 2), *counts] for key, counts in usage.items() if counts[0] > 0]

    def usage(self, disc_id: str | None = None) -> dict[str, Any]:
        """token 用量。每行是：日期、模型、思考强度，然后是 sessions._usage_of 说明的各项用量。

        Claude 的来自会话记录：不给会话时列出全部会话，各分主会话和子代理；给出时列出这场会话里的每个代理。
        calls 是 GPT 和 Gemini 的，来自任务记录，见 _calls。
        """
        copied, by_model = self._copied(), dict[str, int]()
        records = list(self.index.files.items())
        for _, rec in records:
            for key, counts in list(rec["usage"].items()):
                model = key.split("|", 2)[1]
                by_model[model] = by_model.get(model, 0) + sum(counts[1:5])
        models = sorted(by_model, key=lambda m: -by_model[m])  # 全部用量的顺序：同一个模型在哪一页都是同一种颜色
        head = {"models": models, "ready": self.index.ready, **self._calls(disc_id)}
        if disc_id:
            disc = self.discussions.get(disc_id)
            found = dict(records)
            agents = [{"id": "main", "title": None, "level": 0, "rows": self._usage_rows(found[disc["path"]], copied.get(disc["path"], {})),
                       "copied": sum(n[0] for n in copied.get(disc["path"], {}).values())}] if disc and disc["path"] in found else []
            info = {a["id"]: a for a in self.subagents(disc_id)["agents"]} if disc else {}
            for path in disc["agents"] if disc else []:
                a = info.get(sessions.agent_id(path))
                if a and path in found:
                    agents.append({k: a[k] for k in ("id", "title", "level", "kind", "status")} | {
                        "rows": self._usage_rows(found[path], copied.get(path, {})), "copied": sum(n[0] for n in copied.get(path, {}).values())})
            return head | {"agents": agents}
        out: dict[str, dict[str, Any]] = {}
        for path, rec in records:
            sid, main = sessions.session_of(path)
            if sid not in out:
                own = self.index.files.get(main) or rec
                out[sid] = {"id": sid, "title": own["title"] or own["auto_title"] or self._first_words(main), "cwd": own["cwd"], "project": folder_name(own["cwd"]),
                            "listed": sid in self.discussions, "path": main, "subs": 0, "main": [], "agents": {}}
            rows = self._usage_rows(rec, copied.get(path, {}))
            if rec["sub"] is None:
                out[sid]["main"] = rows
            else:
                out[sid]["subs"] += bool(rows)
                for row in rows:  # 子代理很多，合在一起
                    sessions.add_usage(out[sid]["agents"], "|".join(row[:3]), row[3:])
        for one in out.values():
            one["agents"] = [[*key.split("|", 2), *counts] for key, counts in one["agents"].items()]
        return head | {"sessions": [s for s in out.values() if s["main"] or s["agents"]]}

    def _calls(self, disc_id: str | None) -> dict[str, Any]:
        """Claude 对 GPT 和 Gemini 的调用，不含用户在本程序里直接发起的。每行的用量后面还有：完成的次数、没有记录用量的次数、完成的任务共用的秒数。

        不给讨论时，calls 是每场讨论一项，按模型和强度合计；给出时是这一场里的每次调用。outside 是两方各自的模型，用得多的在前。
        """
        jobs, discussions = self.jobs, self.discussions
        own = spent(list(jobs.values()))  # 续谈要减去之前的累计值，所以用户发起的也要参与计算
        rows: dict[str, list[Any]] = {}
        count: dict[str, dict[str, int]] = {"codex": {}, "agy": {}}
        for key, job in jobs.items():
            start, end, done = epoch(job["created"]), epoch(job["finished"]), job["status"] == "completed"
            if start is None or job["viewer"]:
                continue
            seconds = max(0, round(end - start)) if done and end else 0
            rows[key] = [str(date.fromtimestamp(start)), job["model"] or "", job["effort"] or "", 1, *(own[key] or [0] * 5), int(done), int(own[key] is None), seconds]
            seen = count[job["agent"]]
            seen[rows[key][1]] = seen.get(rows[key][1], 0) + 1
        outside = {agent: sorted(seen, key=lambda m: -seen[m]) for agent, seen in count.items()}
        if disc_id:
            calls, number = [], {"codex": 0, "agy": 0}  # 编号与对话里的一致
            for key in (discussions.get(disc_id) or {"jobs": []})["jobs"]:
                if job := jobs.get(key):
                    number[job["agent"]] += 1
                    if key in rows:
                        calls.append({k: summary(job)[k] for k in ("key", "agent", "status", "preview")} | {
                            "created": epoch(job["created"]), "number": number[job["agent"]], "rows": [rows[key]]})
            return {"outside": outside, "calls": calls}
        out, taken = [], set[str]()
        for disc in sorted(discussions.values(), key=lambda d: min((rows[k][0] for k in d["jobs"] if k in rows), default="")):
            sums: dict[str, dict[str, list[int]]] = {"codex": {}, "agy": {}}
            for key in disc["jobs"]:
                if key in rows and key not in taken:  # 分叉的会话与原来的会话有相同的调用，只算一次
                    taken.add(key)
                    sessions.add_usage(sums[jobs[key]["agent"]], "|".join(rows[key][:3]), rows[key][3:])
            if any(sums.values()):
                out.append({k: disc[k] for k in ("id", "title", "cwd", "project")} | {"linked": disc["kind"] == "session"} | {
                    agent: [[*key.split("|", 2), *counts] for key, counts in total.items()] for agent, total in sums.items()})
        return {"outside": outside, "calls": out}

    def stepper(self, disc_id: str, agent: str) -> Callable[[str], dict[str, Any] | None]:
        """导出用：返回一个函数，逐次取工具调用的完整输入输出，不必每次重新读记录。读不到时为 None。"""
        path = self._agent_path(disc_id, agent)
        reader = self._reader(path, "full") if path else None

        def step(use_id: str) -> dict[str, Any] | None:
            try:
                return reader.step(use_id, sys.maxsize) if reader else None
            except (OSError, *sessions.MALFORMED):
                return None

        return step

    def briefs(self, disc_id: str) -> dict[str, dict[str, str]]:
        """每个子代理收到的任务和交回的内容。来自索引，各保留开头约 3000 个字符。"""
        disc = self.discussions.get(disc_id)
        return {sessions.agent_id(p): {"task": rec["sub"]["task"], "reply": rec["sub"]["handback"] or rec["sub"]["said"]}
                for p, rec in self._agent_records(disc)} if disc else {}

    def _agent_path(self, disc_id: str, agent: str) -> str | None:
        disc = self.discussions.get(disc_id)
        if disc is None:
            return None
        if agent == "main":
            return disc["path"]
        return next((p for p, _ in self._agent_records(disc) if sessions.agent_id(p) == agent), None)

    # ---------------- 发消息 ----------------

    def send(self, request: dict[str, Any], workspace: Path) -> dict[str, Any]:
        """向一方或两方发消息。conversation 为 auto（接着最近一次）、new（新开）或具体的会话 id。"""
        prompt = str(request.get("prompt") or "").strip()
        targets = [a for a in ("codex", "agy") if a in (request.get("targets") or [])]
        if not prompt or not targets:
            return {"errors": [{"agent": None, "code": "empty"}]}
        disc = self.discussions.get(request.get("discussion") or "")
        disc_id = disc["id"] if disc else f"chat:{uuid.uuid4()}"
        errors = []
        for agent in targets:
            conversation, cwd = None, request.get("cwd") or (disc["cwd"] if disc else None)
            mine = [self.jobs[k] for k in disc["jobs"] if self.jobs[k]["agent"] == agent and self.jobs[k]["conversation"]] if disc else []
            choice = request.get("conversation") or "auto"
            if choice != "new" and mine:
                last = mine[-1] if choice == "auto" else next((j for j in reversed(mine) if j["conversation"] == choice), None)
                if last:
                    conversation = last["conversation"]
                    if any(j["status"] == "running" for j in mine if j["conversation"] == conversation):
                        errors.append({"agent": agent, "code": "busy"})
                        continue
                    if last["cwd"] and os.path.isdir(last["cwd"]):
                        cwd = last["cwd"]  # 续谈沿用原来的工作目录，对方引用的相对路径才仍然有效
            if not cwd:
                workspace.mkdir(parents=True, exist_ok=True)
                cwd = str(workspace)
            try:
                agents.send(agent, prompt, discussion=disc_id, cwd=cwd, conversation=conversation,
                            write=request.get("access") == "write", model=(request.get("models") or {}).get(agent) or None)
            except agents.LaunchError as exc:
                errors.append({"agent": agent, "code": str(exc)})
        self.refresh(scan=False)
        return {"discussion": disc_id if disc_id in self.discussions else None, "errors": errors}

    def cancel(self, key: str) -> dict[str, Any]:
        """停止任务。只允许停止从 APP 里发起的，不碰 Claude 正在用的任务。"""
        job = self.jobs.get(key)
        if job is None or job["viewer"] is None or job["status"] != "running" or not job["dir"]:
            return {"ok": False}
        if not runner.cancel_job(Path(job["dir"])):
            return {"ok": False, "code": "unsure"}
        self.refresh(scan=False)
        return {"ok": True}

    # ---------------- 文件 ----------------

    def discussion_files(self, disc_id: str) -> dict[str, Any]:
        jobs, discussions, _ = self._shown
        disc = discussions.get(disc_id)
        if disc is None:
            return {"files": [], "agents": []}
        out: dict[tuple[str, str], dict[str, Any]] = {}

        def add(path: str, who: str, kind: str, at: float | None, job: str | None) -> None:
            if not os.path.isabs(path):
                path = os.path.join(disc["cwd"] or "", path)
            item = {**files.describe(os.path.normpath(path)), "who": who, "kind": kind, "at": at, "job": job}
            old = out.get((who, os.path.normcase(item["path"])))
            if old is None or kind != "mentioned":
                if old and old["kind"] in ("add", "write") and kind == "update":
                    item["kind"] = old["kind"]
                out[(who, os.path.normcase(item["path"]))] = item

        for key in disc["jobs"]:
            job = jobs[key]
            at = epoch(job["finished"]) or epoch(job["created"])
            outputs = self._outputs(job, epoch(job["created"]) or 0, at or 0)
            for f in outputs["made"] + outputs["refs"]:
                add(f["path"], job["agent"], f["kind"], at, key)
        for ev in self._read_events(disc["path"]) if disc["path"] else []:
            if ev["type"] == "claude_file":
                add(ev["path"], "claude", ev["kind"], epoch(ev["at"]), None)
        owned = self._owned(disc)
        titles = {a["id"]: a for a in self.subagents(disc_id)["agents"]}
        team = [{"id": a["id"], "title": a["title"], "level": a["level"], "at": a["finished"] or a["created"], "files": made}
                for p, rec in self._agent_records(disc) if (a := titles[sessions.agent_id(p)]) and (made := self._agent_files(rec, owned))]
        return {"files": sorted(out.values(), key=lambda f: -(f["at"] or 0)), "agents": sorted(team, key=lambda a: -(a["at"] or 0))}

    def guess_files(self, key: str) -> dict[str, Any]:
        job = self.jobs.get(key)
        start = epoch(job["created"]) if job else None
        if job is None or start is None:
            return {"files": [], "partial": False, "searched": False}
        result = files.changed_between(job["cwd"], start, epoch(job["finished"]) or time.time())
        known = {os.path.normcase(f["path"]) for f in job["files"]}
        result["files"] = [files.describe(f["path"]) | {"kind": "changed"} for f in result["files"]
                           if os.path.normcase(f["path"]) not in known]
        return result

    # ---------------- 搜索 ----------------

    def search(self, query: str, within: list[str] | None = None, limit: int = 200, each: int = 12) -> dict[str, Any]:
        """在各场讨论里查找，最近的在前。within 限定讨论的范围；还有更多没列出时 more 为真。

        每场里任务、子代理、主会话的发言各自最多 each 条，免得某一类很多时把其他的挤掉；总共约 limit 条。
        """
        needle = query.strip().lower()
        found: dict[str, Any] = {"hits": [], "more": False}
        if not needle:
            return found
        jobs, discussions, _ = self._shown
        chosen = discussions.values() if within is None else [discussions[i] for i in within if i in discussions]
        for disc in sorted(chosen, key=lambda d: -d["last"]):
            hits = []
            for kind in self._hits(disc, jobs, needle):
                part = list(itertools.islice(kind, each + 1))
                found["more"] |= len(part) > each
                hits += part[:each]
            if needle in disc["title"].lower():
                found["hits"].append({"disc": disc["id"], "title": disc["title"], "entry": None, "who": None, "at": disc["last"], "snippet": disc["cwd"] or ""})
            found["hits"] += sorted(hits, key=lambda h: -(h["at"] or 0))
            if len(found["hits"]) >= limit:
                found["more"] = True
                break
        return found

    def _hits(self, disc: dict[str, Any], jobs: dict[str, dict[str, Any]], needle: str) -> list[Iterator[dict[str, Any]]]:
        """一场讨论里的匹配，按任务、子代理、主会话的发言分成三类，每类里新的在前。"""
        def hit(texts: Iterable[str], who: str, at: float | None, entry: str | None = None, **extra: Any) -> Iterator[dict[str, Any]]:
            for text in texts:
                if (pos := text.lower().find(needle)) >= 0:
                    start = max(0, pos - 40)
                    snippet = ("…" if start else "") + " ".join(text[start: pos + len(needle) + 80].split())
                    yield {"disc": disc["id"], "title": disc["title"], "entry": entry, "who": who, "at": at, "snippet": snippet, **extra}
                    return

        def asked() -> Iterator[dict[str, Any]]:
            for key in reversed(disc["jobs"]):
                job = jobs[key]
                created, finished = epoch(job["created"]), epoch(job["finished"])
                answers = [job["final"], *(i["text"] for i in job["items"] if i["type"] == "message"), *(f["path"] for f in job["files"])]
                yield from hit(answers, job["agent"], finished or created, f"a:{key}")
                yield from hit([job["prompt"]], "user" if job["viewer"] else "claude", created, f"q:{key}")

        def team() -> Iterator[dict[str, Any]]:
            for path, rec in reversed(self._agent_records(disc)):
                info = self._agent_info(path, rec)
                yield from hit((info["title"], rec["sub"]["task"], rec["sub"]["handback"], rec["sub"]["said"]), "claude", info["created"],
                               agent=info["id"], name=info["title"])

        def said() -> Iterator[dict[str, Any]]:
            for i, ev in reversed(list(enumerate(self._read_events(disc["path"]) if disc["path"] else []))):
                if ev["type"] in ("user", "claude"):
                    yield from hit([ev["text"]], ev["type"], epoch(ev["at"]), f"e:{i}")  # 编号与 timeline 一致

        return [asked(), team(), said()]
