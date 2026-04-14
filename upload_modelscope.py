#!/usr/bin/env python3
"""ModelScope 上传入口脚本。

该脚本只是调用包内实现 `audio_data.modelscope_upload.main`，
保留为独立运行时的薄包装入口，方便直接执行或在容器中运行。

示例：
1) 通过环境变量提供 token 并上传目录：
   MODELSCOPE_API_TOKEN=xxx python upload_modelscope.py --repo-id owner/dataset --local-path /path/to/dir

2) 作为模块调用（推荐在项目环境中）：
   python -m audio_data upload-modelscope --repo-id owner/dataset --local-path /path/to/dir

说明：更多参数请使用 `--help` 查看，或参考包内说明。
"""

from audio_data.modelscope_upload import main


if __name__ == "__main__":
    raise SystemExit(main())
