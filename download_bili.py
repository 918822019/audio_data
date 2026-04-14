#!/usr/bin/env python3
"""下载入口。

参数查看：
    python download_bili.py --help
    python -m audio_data download --help
"""
from audio_data.downloader import main


if __name__ == "__main__":
    raise SystemExit(main())
