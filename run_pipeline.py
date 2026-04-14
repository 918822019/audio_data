#!/usr/bin/env python3
"""完整流水线入口。

参数查看：
    python run_pipeline.py --help
    python -m audio_data pipeline --help
"""
from audio_data.pipeline import main


if __name__ == "__main__":
    raise SystemExit(main())
