"""打包脚本里不需要真正打包就能检查的部分。"""

import re
import sys
import sysconfig
from importlib import metadata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "packaging"))

import build  # noqa: E402
import check  # noqa: E402
import notices  # noqa: E402

COMMAND = [sys.executable, "-m", "claude_subagent_tree"]


@pytest.fixture
def licenses(tmp_path):
    """补齐全部手工放置的许可，文字是编造的。"""
    folder = tmp_path / "licenses"
    folder.mkdir()
    for name in notices.COMPONENTS:
        (folder / f"{name}.txt").write_text(f"{name} 的许可", encoding="utf-8")
    for name in notices.runtime_distributions() | {"pyinstaller"}:
        if not notices.distribution_texts(name):
            (folder / f"{name}.txt").write_text(f"{name} 的许可", encoding="utf-8")
    return folder


def test_notices_cover_every_dependency(licenses):
    names = notices.runtime_distributions()
    assert {"pywebview", "pythonnet", "clr-loader", "cffi", "bottle", "proxy-tools", "typing-extensions"} <= names
    assert not {"pytest", "ruff", "pyqt6", notices.APP} & names  # 开发工具和没有启用的可选依赖不算
    text = notices.build([], folder=licenses)
    for name in names:
        assert re.search(rf"^{re.escape(metadata.metadata(name)['Name'])} \d", text, re.MULTILINE), name
    assert "Microsoft.Web.WebView2 的许可" in text and "PYTHON SOFTWARE FOUNDATION LICENSE" in text


@pytest.mark.parametrize("name", [*notices.COMPONENTS, "proxy-tools"])
def test_missing_license_stops_the_build(licenses, name):
    for content in (None, "  \n"):
        path = licenses / f"{name}.txt"
        path.unlink() if content is None else path.write_text(content, encoding="utf-8")
        with pytest.raises(notices.MissingLicense, match=re.escape(name)):
            notices.build([], folder=licenses)


def test_missing_python_license_stops_the_build(licenses, tmp_path):
    with pytest.raises(notices.MissingLicense, match="Python"):
        notices.build([], folder=licenses, python=tmp_path / "none.txt")


def test_bundled_files_are_traced_to_their_package(licenses):
    site = Path(sysconfig.get_paths()["purelib"])
    pytest_file = str(metadata.distribution("pytest").locate_file("pytest/__init__.py"))
    sources = [pytest_file, str(ROOT / "src" / "claude_subagent_tree" / "main.py"), sys.executable]
    assert notices.bundled_distributions(sources) == {"pytest"}
    assert re.search(r"^pytest \d", notices.build(sources, folder=licenses), re.MULTILINE)  # 依赖列表之外、实际打包进去的也要有许可
    with pytest.raises(notices.MissingLicense, match="unknown.py"):
        notices.bundled_distributions([str(site / "unknown.py")])


@pytest.mark.parametrize("version,numbers", [("0.1.0", "0, 1, 0, 0"), ("0.2.0-rc.1", "0, 2, 0, 0"), ("1.2rc1", "1, 2, 0, 0"), ("1.2.3.4.5", "1, 2, 3, 4")])
def test_version_numbers(version, numbers):
    assert build.version_numbers(version) == numbers


def test_version_is_written_in_one_place():
    assert build.VERSION == check.__version__
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'dynamic = ["version"]' in project and not re.search(r"^version\s*=", project, re.MULTILINE)


def test_package_check_passes_on_the_source(tmp_path):
    """用源码方式代替打包后的程序，确认检查脚本本身可用。"""
    check.check_start(COMMAND, tmp_path)
    check.check_job(COMMAND, tmp_path)
    check.check_scan(COMMAND, tmp_path)


def test_package_check_finds_problems(tmp_path, monkeypatch):
    with pytest.raises(check.CheckFailed, match="ClaudeSubagentTree.exe"):
        check.check(tmp_path)
    broken = [sys.executable, "-c", "import sys; sys.exit(3)"]
    for step in (check.check_start, check.check_job, check.check_scan):
        with pytest.raises(check.CheckFailed, match="3"):
            step(broken, tmp_path)
    extra = tmp_path / "ui"
    extra.mkdir()
    (extra / "new.js").write_text("x", encoding="utf-8")
    monkeypatch.setattr(check, "UI", extra)
    with pytest.raises(check.CheckFailed, match="new.js"):
        check.check_start(COMMAND, tmp_path)
