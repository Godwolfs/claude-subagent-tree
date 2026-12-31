"""检查打包好的程序：文件齐全、能启动、能运行任务、能扫描记录。用假的命令行工具，不发出真实请求，也不显示窗口。

用法：uv run python packaging/check.py <程序目录或免安装 zip>
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from claude_subagent_tree import __version__, runner, sessions  # noqa: E402

UI = ROOT / "src" / "claude_subagent_tree" / "ui"
FILES = ("ClaudeSubagentTree.exe", "LICENSE", "README.md", "README.zh-CN.md", "THIRD-PARTY-NOTICES.txt")


class CheckFailed(Exception):
    """打包结果不能用。"""


def _run(argv: list[str], tmp: Path) -> None:
    env = {**os.environ, "CLAUDE_SUBAGENT_TREE_HOME": str(tmp / "home")}  # 不碰本机正在使用的数据目录
    try:
        code = subprocess.run(argv, cwd=tmp, env=env, stdin=subprocess.DEVNULL, timeout=120, check=False,
                              creationflags=subprocess.CREATE_NO_WINDOW).returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CheckFailed(f"{argv[-2]} 没有完成：{exc}") from exc
    if code:
        raise CheckFailed(f"{argv[-2]} 的退出码是 {code}")


def check_start(command: list[str], tmp: Path) -> None:
    """程序能载入全部模块和窗口组件，界面文件与源码一致，界面能启动。"""
    report = tmp / "report.json"
    _run([*command, "--self-check", str(report)], tmp)
    data = runner.read_json(report)
    if data.get("version") != __version__:
        raise CheckFailed(f"程序版本是 {data.get('version')}，源码是 {__version__}")
    expected = {p.relative_to(UI).as_posix() for p in UI.rglob("*") if p.is_file()}
    if lost := expected - set(data.get("ui") or []):
        raise CheckFailed("缺少界面文件：" + "、".join(sorted(lost)))
    if data.get("page") is None:
        print("没有 WebView2，跳过界面检查")
    elif not data["page"]:
        raise CheckFailed("界面没有启动，窗口是空白的")


def check_job(command: list[str], tmp: Path) -> None:
    """run-job 能运行命令行工具并留下完整记录。"""
    job = runner.prepare_job(tmp / "jobs", "exec", {})
    last, text = job / "last_message.txt", '第一行 "引号"\n第二行 & <尖括号>'
    argv = [sys.executable, str(ROOT / "tests" / "fake_cli.py"), "exec", "-o", str(last), "-"]
    runner.write_json(job / "meta.json", {**runner.read_json(job / "meta.json"), "argv": argv, "cwd": str(tmp)})
    (job / "stdin.txt").write_text(text, encoding="utf-8")
    _run([*command, "run-job", str(job)], tmp)
    done = runner.read_json(job / "exit.json")
    if done.get("exit_code") != 0:
        raise CheckFailed(f"任务没有正常完成：{done or '没有 exit.json'}")
    if not last.is_file() or last.read_text(encoding="utf-8") != "收到：" + text:
        raise CheckFailed("任务收到的内容与发送的不一致")


def check_scan(command: list[str], tmp: Path) -> None:
    """scan 能从标准输入收到要读的记录，并从标准输出返回结果。"""
    record = tmp / "记录.jsonl"
    record.write_text(json.dumps({"type": "custom-title", "customTitle": "标题"}, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    try:
        done = subprocess.run([*command, "scan"], input=json.dumps([str(record), sessions._new_record()]).encode() + b"\n", cwd=tmp, timeout=120,
                              check=False, stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
        if done.returncode:
            raise CheckFailed(f"scan 的退出码是 {done.returncode}")
        title = json.loads(done.stdout)["title"]
    except (OSError, subprocess.TimeoutExpired, ValueError, TypeError, KeyError) as exc:
        raise CheckFailed(f"scan 没有返回结果：{exc}") from exc
    if title != "标题":
        raise CheckFailed(f"scan 读到的标题是 {title}")


def check(app: Path) -> None:
    app = app.resolve()
    if lost := [name for name in FILES if not (app / name).is_file() or not (app / name).stat().st_size]:
        raise CheckFailed("缺少文件：" + "、".join(lost))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        command = [str(app / "ClaudeSubagentTree.exe")]
        check_start(command, Path(tmp))
        check_job(command, Path(tmp))
        check_scan(command, Path(tmp))
    print(f"检查通过：{app}")


def main(target: Path) -> None:
    if target.suffix.lower() != ".zip":
        check(target)
        return
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        shutil.unpack_archive(target, tmp)
        check(Path(tmp) / "ClaudeSubagentTree")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    try:
        main(Path(sys.argv[1]))
    except CheckFailed as exc:
        sys.exit(f"检查没有通过：{exc}")
