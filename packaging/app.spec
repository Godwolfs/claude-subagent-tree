# PyInstaller 配置：uv run pyinstaller packaging/app.spec --noconfirm
import json
from pathlib import Path

root = Path(SPECPATH).parent
package = root / "src" / "claude_subagent_tree"

a = Analysis(
    [str(package / "__main__.py")],
    pathex=[str(root / "src")],
    datas=[(str(package / "ui"), "claude_subagent_tree/ui")],
    excludes=["tkinter", "PIL", "numpy", "PyQt5", "PyQt6", "PySide6", "gi", "pytest"],
)
# 记下打包进去的文件来自哪里，build.py 据此核对第三方许可
sources = [entry[1] for entry in [*a.pure, *a.binaries, *a.datas] if entry[1]]
(root / "build" / "bundled.json").write_text(json.dumps(sources, ensure_ascii=False), encoding="utf-8")
exe = EXE(
    PYZ(a.pure),
    a.scripts,
    exclude_binaries=True,
    name="ClaudeSubagentTree",
    icon=str(package / "ui" / "app.ico"),
    version=str(root / "build" / "version_info.txt"),
    console=False,
    upx=False,
)
COLLECT(exe, a.binaries, a.datas, name="ClaudeSubagentTree", upx=False)
