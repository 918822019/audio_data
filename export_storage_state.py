from playwright.sync_api import sync_playwright
import argparse
import logging
import os

from audio_data.paths import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_STORAGE_STATE_FILE,
    ensure_parent,
)
from audio_data.project_config import (
    get_config_section,
    get_config_value,
    load_project_config,
    resolve_configured_path,
)

"""
在交互式 headful 浏览器中登录目标站点后导出 storage_state。
用法：
  1. 确保已安装 Playwright：`pip install playwright`
  2. 安装浏览器二进制：`playwright install` 或 `playwright install chromium`
  3. 运行：`python export_storage_state.py`

脚本会打开一个可见浏览器窗口，请在窗口中手动完成登录，完成后在终端回车继续。
导出的文件默认保存到 `config/state.json`，也可通过 `config.json` 中的 `state_path` 覆盖。
"""


logger = logging.getLogger(__name__)
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)


EXPORT_STATE_CONFIG_HELP = """config.json 的 export_state 段支持字段：
    state_path   导出的 storage state 文件路径
    start_url    浏览器打开后的起始 URL
"""


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="打开浏览器手动登录后导出 Playwright storage state。支持从 config.json 的 export_state 段读取默认参数。",
        epilog=EXPORT_STATE_CONFIG_HELP,
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument(
        "--config",
        default=DEFAULT_CONFIG_FILE,
        help=f"配置文件路径（默认 {DEFAULT_CONFIG_FILE}）",
    )
    parser.add_argument(
        "--output",
        help="直接指定导出的 storage state 文件路径；优先级高于 config.json 中的 state_path。",
    )
    parser.add_argument(
        "--start-url",
        help="启动后先打开的页面 URL。",
    )
    args = parser.parse_args(argv)

    config = load_project_config(args.config, logger=logger)
    export_state_config = get_config_section(
        config,
        "export_state",
        fallback_to_root=True,
    )
    start_url = get_config_value(
        {"start_url": args.start_url} if args.start_url else {},
        export_state_config,
        "start_url",
        "https://www.bilibili.com",
    )
    out = args.output or resolve_configured_path(
        export_state_config,
        "state_path",
        DEFAULT_STORAGE_STATE_FILE,
    )

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        try:
            page.goto(start_url, timeout=60000)
        except Exception:
            pass
        print("浏览器已打开。请在浏览器窗口完成登录，然后回到终端按回车继续...")
        input()
        out = os.fspath(ensure_parent(out, DEFAULT_STORAGE_STATE_FILE))
        try:
            context.storage_state(path=out)
            print(f"storage_state 已保存为 {out}")
        except Exception as e:
            print("保存 storage_state 失败：", e)
        try:
            browser.close()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
