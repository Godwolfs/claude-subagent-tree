"""程序入口。打包后同一个 exe 也负责运行任务（run-job），这时不加载界面。"""

import sys
from pathlib import Path


def run() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "run-job":
        from agent_talk_viewer.runner import run_job

        return run_job(Path(sys.argv[2]))
    from agent_talk_viewer.main import main

    main()
    return 0


if __name__ == "__main__":
    sys.exit(run())
