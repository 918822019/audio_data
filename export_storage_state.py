from playwright.sync_api import sync_playwright
import json
import os

"""
在交互式 headful 浏览器中登录目标站点后导出 storage_state 到 state.json。
用法：
  1. 确保已安装 Playwright：`pip install playwright`
  2. 安装浏览器二进制：`playwright install` 或 `playwright install chromium`
  3. 运行：`python export_storage_state.py`

脚本会打开一个可见浏览器窗口，请在窗口中手动完成登录，完成后在终端回车继续。
导出的 `state.json` 会保存在脚本所在目录（项目根）。
"""


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        try:
            page.goto("https://www.bilibili.com", timeout=60000)
        except Exception:
            pass
        print("浏览器已打开。请在浏览器窗口完成登录，然后回到终端按回车继续...")
        input()
        # 尝试从 config.json 读取输出路径（若存在）
        out = "state.json"
        cfg_path = "config.json"
        if os.path.exists(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as cf:
                    cfg = json.load(cf)
                    out = cfg.get("state_path", out)
            except Exception as e:
                print("读取配置文件失败，使用默认 state.json：", e)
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
    main()
