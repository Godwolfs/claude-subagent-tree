"""代替 codex / agy 的假命令行工具：按真实工具的输出格式回显收到的内容。"""

import json
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.stdin.reconfigure(encoding="utf-8")
args = sys.argv[1:]


def out(obj):
    print(json.dumps(obj, ensure_ascii=False), flush=True)


if args[:2] == ["debug", "models"]:
    out({"models": [{"slug": "gpt-a", "display_name": "GPT A", "visibility": "list"}, {"slug": "hidden", "visibility": "hide"}]})
elif args == ["models"]:
    print("gem-a\tGemini A\n说明文字")
elif args[0] == "exec":
    prompt = sys.stdin.read()
    thread = args[-2] if "resume" in args else "thread-new"
    out({"type": "thread.started", "thread_id": thread})
    if "慢" in prompt:
        time.sleep(60)
    out({"type": "item.completed", "item": {"type": "agent_message", "text": "收到：" + prompt}})
    Path(args[args.index("-o") + 1]).write_text("收到：" + prompt, encoding="utf-8")
    out({"type": "turn.completed", "usage": {}})
else:
    prompt = next(a[8:] for a in args if a.startswith("--print="))
    conv = next((a.split("=", 1)[1] for a in args if a.startswith("--conversation=")), "conv-new")
    out({"event": "init", "conversation_id": conv, "init": {"model": "gem-a"}})
    out({"event": "result", "result": {"conversation_id": conv, "status": "SUCCESS", "response": "收到：" + prompt}})
