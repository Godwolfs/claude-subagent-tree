"""由 icon.svg 生成 app.ico 和 logo.png。需要 Microsoft Edge 和 Pillow：

    uv run --with pillow python packaging/make_icon.py
"""

import os
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

HERE = Path(__file__).parent
UI = HERE.parent / "src" / "claude_subagent_tree" / "ui"
EDGE = next(p for p in (Path(os.environ[v]) / "Microsoft/Edge/Application/msedge.exe" for v in ("ProgramFiles(x86)", "ProgramFiles")) if p.is_file())

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    page, shot = Path(tmp) / "icon.html", Path(tmp) / "icon.png"
    svg = (HERE / "icon.svg").read_text(encoding="utf-8")
    page.write_text(f"<style>body{{margin:0}}svg{{width:1024px;height:1024px;display:block}}</style>{svg}", encoding="utf-8")
    subprocess.run([str(EDGE), "--headless=new", "--disable-gpu", f"--user-data-dir={tmp}/profile", "--hide-scrollbars",
                    "--default-background-color=00000000", "--window-size=1024,1024", f"--screenshot={shot}", page.as_uri()],
                   check=True, timeout=60, capture_output=True)
    image = Image.open(shot).convert("RGBA").crop((0, 0, 1024, 1024))
image.resize((128, 128), Image.LANCZOS).save(UI / "logo.png", optimize=True)
# 小尺寸用位图格式，窗口标题栏的旧接口读不了 PNG 压缩的小图标
image.save(UI / "app.ico", sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)], bitmap_format="bmp")
print("已生成", UI / "app.ico", UI / "logo.png")
