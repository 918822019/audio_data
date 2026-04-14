#!/usr/bin/env python3
"""提取快照入口。

参数查看：
    python scripts/run_extract.py --help
    python -m audio_data extract --help
"""

from audio_data.extract_snapshot import main


if __name__ == "__main__":
    raise SystemExit(main())
