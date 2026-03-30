# audio_data

轻量的 Playwright + 辅助抓取工具集。

项目结构建议：

- `audio_data/`：库代码（工具函数 `data.py`）
- `config/`：敏感或环境相关的配置（`state.json`, `cookies.txt`）
- `downloads/`：运行时生成的 artifacts（events、截图、结果）
- `playwright_click.py`、`export_storage_state.py`：运行脚本（入口）

快速开始：

1. 创建并激活虚拟环境（可选）：
```bash
python -m venv .venv
source .venv/bin/activate
```
2. 安装依赖：
```bash
pip install -r requirements.txt
playwright install
```
3. 放置你的 `state.json` 和 `cookies.txt` 到 `config/`（`export_storage_state.py` 可帮助导出）。
4. 运行示例脚本：
```bash
python playwright_click.py
```
