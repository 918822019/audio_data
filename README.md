# audio_data

轻量的 B 站音频抓取与 Playwright 辅助工具集，覆盖搜索、媒体提取、下载，以及浏览器状态导出。

仓库现在支持按标准 Python 项目方式安装和使用，可直接执行 `pip install -e .`。

## 目录约定

- `audio_data/`: 核心包
  - `data.py`: 搜索请求与伪装工具
  - `downloader.py`: yt-dlp 下载逻辑与 CLI
  - `pipeline.py`: 搜索 -> 提取 -> 下载流水线
  - `extract_snapshot.py`: 提取结果快照 CLI
  - `paths.py`: 项目级默认路径约定
- `tests/`: 最小单元测试
- `config/`: 本地配置与凭据，例如 `state.json`、`cookies.txt`
- `scripts/`: 便捷脚本，例如 `run_pipeline.sh`、`run_extract.py`
- `state/`: 运行记录、提取快照、失败/成功状态文件
- `downloads/`: 下载文件、截图、日志、事件输出
- 根目录入口脚本: `playwright_click.py`、`export_storage_state.py`、`run_pipeline.py`、`download_bili.py`

项目内部已统一按仓库根目录解析默认路径，因此无论从哪个目录启动，默认都会落到 `config/`、`state/`、`downloads/` 这三类目录下。

## 环境要求

- Python 3.8+
- Playwright
- yt-dlp（下载功能需要）

## 快速开始

1. 创建并激活虚拟环境（可选）

```bash
python -m venv .venv
source .venv/bin/activate
```

2. 以项目方式安装

```bash
pip install -e .
```

如需测试工具：

```bash
pip install -e ".[dev]"
```

3. 安装 Playwright 浏览器

```bash
python -m playwright install
```

4. 准备本地配置

- 可将 `config.example.json` 直接复制为 `config.json` 再按需修改
- 如果你想看每个字段的中文说明，参考 [config.example.jsonc](config.example.jsonc)
- `config/state.json`: 浏览器 storage state
- `config/cookies.txt`: yt-dlp 使用的 cookies
- `config.json`: 运行参数覆盖，已拆成共享段和命令段
  - `query`: pipeline / extract 共用的查询参数和 label 分组
  - `rate_control`: pipeline / extract / download 共用的下载节流参数
  - `click`: 页面点击参数
  - `export_state`: storage state 导出参数
  - `pipeline`: 搜索 -> 提取 -> 下载参数
  - `download`: 仅下载参数
  - `extract`: 仅提取快照参数
  - `modelscope_upload`: 上传本地文件/目录到 ModelScope

`pipeline` 和 `extract` 现在共享 `query` 段：

- `labels`: 推荐写法，建议一关键词一 label；如需手动归类，也兼容一个 label 下多个关键词
- `keyword` / `keywords`: 旧写法，仍兼容

推荐写法示例：

```json
{
  "query": {
    "labels": [
      {
        "label": "御姐",
        "keywords": ["御姐"]
      },
      {
        "label": "高冷御姐",
        "keywords": ["高冷御姐"]
      },
      {
        "label": "强势御姐",
        "keywords": ["强势御姐"]
      },
      {
        "label": "温柔",
        "keywords": ["温柔"]
      },
      {
        "label": "哄睡",
        "keywords": ["哄睡"]
      }
    ]
  }
}
```

程序会自动把下载结果和状态记录按 label 分到不同目录里，所以推荐让 label 直接等于搜索词。
如果你确实想把多个词归到同一桶里，仍然可以把多个关键词放进同一个 label。

如果你要同一轮里同时拿 audio 和 video，保持 `mode: separate` 即可。

下载速率和爬取频率现在也能直接从共享配置里调：

- `limit_rate`: 下载限速，例如 `500K`、`1M`、`2M`
- `sleep_interval` / `max_sleep_interval`: yt-dlp 下载前的等待区间
- `search_delay_min_seconds` / `search_delay_max_seconds`: 每次搜索请求前的等待区间
- `extract_delay_seconds`: 顺序提取页面媒体信息时，每条之间的等待秒数

如果你要更慢、更稳一点，建议：

- 保持 `allow_network_concurrency: false`
- 把 `search_delay_min_seconds` 提到 `1.0` 以上
- 把 `extract_delay_seconds` 设为 `0.5` 到 `2.0`
- 把 `limit_rate` 降到 `500K` 或 `800K`

5. 先看总帮助

```bash
audio-data --help
python -m audio_data --help
```

上面两个命令会直接告诉你：

- 每个命令是干什么的
- 参数来自 `config.json` 还是命令行
- 每个命令的最小可运行示例

继续查看单个命令参数：

```bash
audio-data pipeline --help
audio-data download --help
audio-data extract --help
audio-data click --help
audio-data export-state --help
audio-data upload-modelscope --help
```

`click` 还支持：

```bash
audio-data click --show-config-keys
audio-data pipeline --show-config-keys
audio-data download --show-config-keys
audio-data extract --show-config-keys
audio-data upload-modelscope --show-config-keys
```

6. 常用命令

安装后推荐直接使用 CLI：

```bash
audio-data --help
audio-data export-state --config config.json
audio-data click --config config.json
audio-data pipeline --config config.json
audio-data download --config config.json
audio-data extract --config config.json
audio-data upload-modelscope --config config.json
```

如果只想临时覆盖单个值，也可以继续命令行传参：

```bash
audio-data pipeline --config config.json --keyword "温柔"
audio-data pipeline --keyword "少御" --keyword "温柔"
audio-data extract --config config.json --pages 20
audio-data extract --keyword "少御" --keyword "温柔"
audio-data download --config config.json --urls state/other_urls.txt
audio-data upload-modelscope --repo-id user/my-test-data --local-path downloads --repo-type dataset
```

也可以直接写进配置文件：

```json
{
  "query": {
    "labels": [
      {
        "label": "御姐",
        "keywords": ["御姐"]
      },
      {
        "label": "高冷御姐",
        "keywords": ["高冷御姐"]
      },
      {
        "label": "温柔",
        "keywords": ["温柔"]
      },
      {
        "label": "哄睡",
        "keywords": ["哄睡"]
      }
    ],
    "pages": 3,
    "search_delay_min_seconds": 0.5,
    "search_delay_max_seconds": 1.5,
    "extract_delay_seconds": 0.5,
    "allow_network_concurrency": false
  },
  "rate_control": {
    "limit_rate": "1M",
    "sleep_interval": 3.0,
    "max_sleep_interval": 6.0
  },
  "pipeline": {
    "mode": "separate",
    "download": true
  },
  "extract": {
    "pages": 10,
    "download": false
  }
}
```

其中：

- `query.labels` 推荐写成“搜索词 = label”，这样目录和结果最直观
- `query.labels` 仍兼容一个 label 下挂多个关键词
- `pipeline` 会按 label 自动把下载文件放进不同子目录
- `extract` 会按 label 输出聚合后的结果结构
- `extract.pages` 这类字段可以单独覆盖 `query.pages`

仓库内也保留了原来的兼容入口：

```bash
python export_storage_state.py
python playwright_click.py
python run_pipeline.py --keyword "少御" --pages 3
python download_bili.py --urls state/bilibili_urls.txt
python scripts/run_extract.py --keyword "少御" --pages 10
python upload_modelscope.py --repo-id user/my-test-data --local-path downloads --repo-type dataset
```

也可以直接运行包内 CLI：

```bash
python -m audio_data pipeline --config config.json
python -m audio_data.pipeline --config config.json
python -m audio_data.downloader --config config.json
python -m audio_data.extract_snapshot --config config.json
```

## 验证

```bash
python -m unittest discover -s tests
```

## 说明

- `pyproject.toml` 已提供标准打包配置，可直接用于可编辑安装和命令行入口暴露
- `state/run_extract.py` 保留为旧入口兼容脚本，实际实现已收敛到 `audio_data/extract_snapshot.py`
- 敏感信息和运行产物默认不应提交到版本库
