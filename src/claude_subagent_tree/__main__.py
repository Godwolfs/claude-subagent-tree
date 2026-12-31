"""程序入口。打包后同一个 exe 也负责运行任务（run-job）和扫描记录（scan），这时不加载界面。"""

import sys
from pathlib import Path


def run() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "run-job":
        from claude_subagent_tree.runner import run_job

        return run_job(Path(sys.argv[2]))
    if sys.argv[1:] == ["scan"]:
        from claude_subagent_tree.sessions import scan_worker

        return scan_worker()
    from claude_subagent_tree.main import main

    main()
    return 0


if __name__ == "__main__":
    sys.exit(run())
