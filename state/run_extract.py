#!/usr/bin/env python3
"""兼容旧入口；实际实现已迁移到 audio_data.extract_snapshot。"""

from audio_data.extract_snapshot import main


if __name__ == "__main__":
    raise SystemExit(main())
