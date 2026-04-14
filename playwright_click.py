"""
Playwright 示例：带 headers/cookies 访问 URL 并点击指定按钮。

用法示例：
  1. 安装依赖：`pip install playwright` 然后 `playwright install chromium`
  2. 运行：`python playwright_click.py`

注意：cookies 需为 Playwright 期望的列表格式，示例已给出。
"""

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
import argparse
import logging
import json
import os
import time
from datetime import datetime
import subprocess
import shutil

# 从 data.py 导入伪装与延迟工具
from audio_data.data import random_user_agent, random_delay, pick_proxy
from audio_data.paths import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_COOKIES_FILE,
    DEFAULT_DOWNLOADS_DIR,
    DEFAULT_STORAGE_STATE_FILE,
    ensure_directory,
)
from audio_data.project_config import (
    get_config_section,
    load_project_config,
    resolve_configured_path,
)

logging.basicConfig(level=logging.INFO)


CLICK_CONFIG_HELP = """config.json 的 click 段支持字段：
    url               目标页面 URL
    button_selector   要点击的按钮选择器
    selector_type     选择器类型，支持 css 或 xpath
    state_path        Playwright storage state 文件路径
    cookies_txt       Netscape cookies 文件路径
    out_dir           输出目录，日志/截图/结果都会写到这里
    headless          是否无头运行
    screenshot        是否保存截图
    monitor           是否记录页面事件
    save_events       是否将事件落盘为 JSON
    trace             是否导出 Playwright trace
    headers           额外请求头
    cookies           额外 cookies 列表
"""


def _ensure_file_logger(out_dir=DEFAULT_DOWNLOADS_DIR):
    """确保存在一个文件日志处理器，将日志写入 out_dir/logs/ 下的文件。"""
    out_dir = os.fspath(ensure_directory(out_dir, DEFAULT_DOWNLOADS_DIR))
    log_dir = os.path.join(out_dir, "logs")
    try:
        os.makedirs(log_dir, exist_ok=True)
    except Exception:
        return

    logger = logging.getLogger()
    # 如果已存在 FileHandler，避免重复添加
    has_file_handler = any(isinstance(h, logging.FileHandler) for h in logger.handlers)
    if not has_file_handler:
        fname = os.path.join(log_dir, f"playwright_{int(time.time())}.log")
        fh = logging.FileHandler(fname, encoding="utf-8")
        fh.setLevel(logging.INFO)
        fmt = logging.Formatter("%(asctime)s %(levelname)s: %(message)s")
        fh.setFormatter(fmt)
        logger.addHandler(fh)


def visit_and_click(
    url,
    button_selector,
    headers=None,
    cookies=None,
    state_path=None,
    cookies_txt=None,
    timeout=15000,
    screenshot=False,
    out_dir=DEFAULT_DOWNLOADS_DIR,
    retries=2,
    retry_backoff=1.5,
    headless=True,
    proxy_list=None,
    wait_until="networkidle",
    wait_after_open=7,
    selector_type="css",
    # 监控相关参数
    monitor=False,
    save_events=False,
    events_file=None,
    trace=False,
    trace_path=None,
    event_callback=None,
):
    """访问 `url`（可带 headers/cookies），等待并点击 `button_selector`，返回结果字典。

    - headers: dict
    - cookies: list of dicts, each must include at least `name`, `value`, `domain` (Playwright 格式)
    """
    out_dir = os.fspath(ensure_directory(out_dir, DEFAULT_DOWNLOADS_DIR))
    os.makedirs(out_dir, exist_ok=True)
    # 确保将日志写入文件
    _ensure_file_logger(out_dir)
    # 确保截图目录存在
    screenshots_dir = os.path.join(out_dir, "screenshots")
    os.makedirs(screenshots_dir, exist_ok=True)

    # 事件监控容器（全程记录 Playwright 事件，便于分析）
    events = []

    def log_event(name, data=None):
        ev = {"name": name, "timestamp": int(time.time())}
        if data is not None:
            ev["data"] = data
        events.append(ev)
        try:
            logging.info("EVENT %s: %s", name, data if data is not None else "")
        except Exception:
            pass
        if event_callback:
            try:
                event_callback(ev)
            except Exception as e:
                logging.warning("event_callback error: %s", e)

    attempt = 0
    last_exc = None

    # 如果未提供 User-Agent，则随机生成一个
    if headers is None:
        headers = {}
    if "User-Agent" not in headers:
        headers["User-Agent"] = random_user_agent()

    # 选择代理（如果给定代理池）并转换为 Playwright 接受的格式
    proxy_server = None
    if proxy_list:
        p = pick_proxy(proxy_list)
        if p:
            # pick_proxy 返回 {'http': url, 'https': url}
            proxy_vals = list(p.values())
            if proxy_vals:
                proxy_server = proxy_vals[0]

    while attempt <= retries:
        attempt += 1
        try:
            with sync_playwright() as p:
                if monitor:
                    log_event("playwright_started", {"attempt": attempt})

                launch_kwargs = {"headless": headless}
                if proxy_server:
                    launch_kwargs["proxy"] = {"server": proxy_server}

                log_event("browser_launch_start", {"launch_kwargs": launch_kwargs})
                browser = p.chromium.launch(**launch_kwargs)
                log_event("browser_launched")

                # 使用 user_agent 参数并设置其它 headers
                ua = headers.get("User-Agent")
                # 如果提供了 storage_state 文件（如 state.json），优先使用它来创建上下文
                if state_path and os.path.exists(state_path):
                    context = browser.new_context(
                        storage_state=state_path, user_agent=ua
                    )
                else:
                    context = browser.new_context(user_agent=ua)
                log_event(
                    "context_created",
                    {"storage_state": bool(state_path and os.path.exists(state_path))},
                )
                # 如果需要 tracing（Playwright tracing），在 context 上启动
                if trace:
                    try:
                        context.tracing.start(screenshots=True, snapshots=True)
                        log_event("tracing_started")
                    except Exception as e:
                        logging.warning("无法启动 tracing: %s", e)
                # set_extra_http_headers 需要 dict
                # 过滤掉 User-Agent，因为已通过 new_context 传入
                extra_headers = {
                    k: v for k, v in headers.items() if k.lower() != "user-agent"
                }
                if extra_headers:
                    context.set_extra_http_headers(extra_headers)

                # 如果提供了 cookies.txt（Netscape 格式），尝试解析并注入
                def _parse_cookies_txt(path):
                    out = []
                    try:
                        with open(path, "r", encoding="utf-8") as fh:
                            for line in fh:
                                line = line.strip()
                                if not line or line.startswith("#"):
                                    continue
                                parts = line.split("\t")
                                if len(parts) >= 7:
                                    domain, flag, cpath, secure, expiry, name, value = (
                                        parts[:7]
                                    )
                                    cookie = {
                                        "name": name,
                                        "value": value,
                                        "domain": domain,
                                        "path": cpath,
                                    }
                                    try:
                                        cookie["expires"] = int(expiry)
                                    except Exception:
                                        pass
                                    cookie["httpOnly"] = False
                                    cookie["secure"] = secure.upper() == "TRUE"
                                    out.append(cookie)
                    except Exception as e:
                        logging.warning("解析 cookies.txt 失败: %s", e)
                    return out

                if cookies_txt and os.path.exists(cookies_txt):
                    parsed = _parse_cookies_txt(cookies_txt)
                    if parsed:
                        try:
                            context.add_cookies(parsed)
                            log_event("cookies_added_from_txt", {"count": len(parsed)})
                        except Exception as e:
                            logging.warning(
                                "无法添加来自 cookies.txt 的 cookies: %s", e
                            )

                if cookies:
                    try:
                        context.add_cookies(cookies)
                        log_event("cookies_added", {"count": len(cookies)})
                    except Exception:
                        logging.warning("无法添加 cookies：%s", cookies)

                page = context.new_page()
                log_event("page_created")

                # 仅在 monitor 模式下绑定页面事件监听器
                if monitor:

                    def _on_request(req):
                        try:
                            log_event("request", {"url": req.url, "method": req.method})
                        except Exception:
                            log_event("request", {"url": getattr(req, "url", None)})

                    def _on_response(resp):
                        try:
                            log_event(
                                "response", {"url": resp.url, "status": resp.status}
                            )
                        except Exception:
                            log_event("response", {"url": getattr(resp, "url", None)})

                    def _on_console(msg):
                        try:
                            log_event("console", {"type": msg.type, "text": msg.text})
                        except Exception:
                            log_event("console", {"text": str(msg)})

                    def _on_page_error(err):
                        try:
                            log_event("pageerror", {"error": str(err)})
                        except Exception:
                            log_event("pageerror", {"error": "<unserializable>"})

                    def _on_request_failed(req):
                        try:
                            failure = None
                            if hasattr(req, "failure"):
                                try:
                                    failure = req.failure
                                except Exception:
                                    failure = None
                            log_event(
                                "requestfailed",
                                {"url": getattr(req, "url", None), "failure": failure},
                            )
                        except Exception:
                            log_event(
                                "requestfailed", {"url": getattr(req, "url", None)}
                            )

                    try:
                        page.on("request", _on_request)
                        page.on("response", _on_response)
                        page.on("console", _on_console)
                        page.on("pageerror", _on_page_error)
                        page.on("requestfailed", _on_request_failed)
                        log_event("page_event_listeners_attached")
                    except Exception as e:
                        logging.warning("绑定页面事件监听器失败: %s", e)

                # 将导航/等待/点击操作包裹在 with 内部的局部 try/except
                try:
                    # 访问页面
                    log_event(
                        "navigation_start", {"url": url, "wait_until": wait_until}
                    )
                    resp = page.goto(url, wait_until=wait_until, timeout=timeout)
                    log_event(
                        "navigation_end",
                        {
                            "final_url": page.url,
                            "status": resp.status if resp else None,
                        },
                    )

                    # 在页面打开后等待一段时间再开始查找/点击（默认 7 秒）
                    if wait_after_open and wait_after_open > 0:
                        page.wait_for_timeout(int(wait_after_open * 1000))

                    # 更鲁棒的点击策略：
                    # 1) 直接等待目标可见并点击
                    # 2) 若不可见或失败，尝试点击可能的触发器（如页面的 share 按钮触发器），再点击目标
                    # 3) 若仍失败，尝试 element_handle.force click / JS click / document.evaluate(xpath).click()
                    def _robust_click(
                        page, selector, selector_type="css", timeout=timeout
                    ):
                        sel_expr = (
                            f"xpath={selector}"
                            if selector_type == "xpath"
                            else selector
                        )
                        # 1) 直接等待可见并点击
                        try:
                            page.wait_for_selector(
                                sel_expr, state="visible", timeout=timeout
                            )
                            page.click(sel_expr, timeout=timeout)
                            log_event(
                                "clicked_direct",
                                {"selector": selector, "selector_type": selector_type},
                            )
                            return True
                        except Exception as e:
                            log_event(
                                "click_direct_failed",
                                {"selector": selector, "error": str(e)},
                            )

                        # 2) 尝试点击已知触发器（页面中常见的分享触发器）
                        triggers = [
                            "#share-btn-outer",
                            ".video-share-wrap",
                            ".video-share",
                            ".video-share",
                        ]
                        for trig in triggers:
                            try:
                                t = page.query_selector(trig)
                                if t:
                                    try:
                                        t.scroll_into_view_if_needed()
                                    except Exception:
                                        pass
                                    try:
                                        t.click(timeout=3000)
                                        log_event("trigger_clicked", {"trigger": trig})
                                    except Exception as e:
                                        log_event(
                                            "trigger_click_failed",
                                            {"trigger": trig, "error": str(e)},
                                        )
                                    # 等待目标出现并尝试点击
                                    try:
                                        page.wait_for_selector(
                                            sel_expr, state="visible", timeout=3000
                                        )
                                        page.click(sel_expr, timeout=3000)
                                        log_event(
                                            "clicked_after_trigger",
                                            {"selector": selector, "trigger": trig},
                                        )
                                        return True
                                    except Exception:
                                        pass
                            except Exception as e:
                                log_event(
                                    "trigger_query_failed",
                                    {"trigger": trig, "error": str(e)},
                                )

                        # 3) 元素句柄强制点击 / JS 点击回退
                        try:
                            el = page.query_selector(sel_expr)
                            if el:
                                try:
                                    el.scroll_into_view_if_needed()
                                except Exception:
                                    pass
                                try:
                                    el.click(force=True, timeout=3000)
                                    log_event("clicked_force", {"selector": selector})
                                    return True
                                except Exception as e:
                                    log_event("force_click_failed", {"error": str(e)})
                                try:
                                    page.evaluate("(el)=>el.click()", el)
                                    log_event("clicked_via_js", {"selector": selector})
                                    return True
                                except Exception as e:
                                    log_event("js_click_failed", {"error": str(e)})
                        except Exception as e:
                            log_event(
                                "query_el_failed",
                                {"selector": selector, "error": str(e)},
                            )

                        # 最后一招：如果是 xpath，通过 document.evaluate 找到并点击
                        if selector_type == "xpath":
                            try:
                                ok = page.evaluate(
                                    """
                                    (xp) => {
                                        const r = document.evaluate(xp, document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null);
                                        const n = r.singleNodeValue;
                                        if (n) { try { n.scrollIntoView(); n.click(); return true } catch(e){ return false } }
                                        return false
                                    }
                                    """,
                                    selector,
                                )
                                if ok:
                                    log_event(
                                        "clicked_via_eval_xpath", {"selector": selector}
                                    )
                                    return True
                            except Exception as e:
                                log_event("eval_xpath_failed", {"error": str(e)})

                        return False

                    clicked_ok = _robust_click(page, button_selector, selector_type)
                    if not clicked_ok:
                        raise Exception(f"点击失败: {button_selector}")
                    log_event(
                        "clicked",
                        {"selector": button_selector, "selector_type": selector_type},
                    )

                    # 小延迟，模仿人类行为
                    random_delay(0.3, 1.0)

                    result = {
                        "final_url": page.url,
                        "goto_status": resp.status if resp else None,
                        "attempt": attempt,
                        "timestamp": int(time.time()),
                    }

                    # 读取系统剪贴板（macOS 优先使用 pbpaste），并保存为 JSON 文件
                    try:
                        clipboard_text = None
                        try:
                            clipboard_text = _read_clipboard_text(page)
                        except Exception:
                            clipboard_text = None
                        if clipboard_text:
                            try:
                                parsed = json.loads(clipboard_text)
                            except Exception:
                                parsed = {"text": clipboard_text}
                            cb_name = f"clipboard_{int(time.time())}.json"
                            cb_path = save_json(parsed, cb_name, out_dir)
                            log_event("clipboard_saved", {"path": cb_path})
                            result["clipboard_path"] = cb_path
                        else:
                            log_event("clipboard_empty")
                    except Exception as e:
                        logging.warning("保存剪贴板失败: %s", e)
                        log_event("clipboard_error", {"error": str(e)})

                    if screenshot:
                        path = os.path.join(
                            out_dir, f"screenshot_{int(time.time())}.png"
                        )
                        page.screenshot(path=path)
                        result["screenshot"] = path

                    # 如果启用了 tracing，停止并导出
                    if trace:
                        try:
                            tp = trace_path or os.path.join(
                                out_dir, f"trace_{int(time.time())}.zip"
                            )
                            context.tracing.stop(path=tp)
                            log_event("tracing_stopped", {"path": tp})
                            result["trace_path"] = tp
                        except Exception as e:
                            logging.warning("停止 tracing 失败: %s", e)

                    # 保存事件日志（如果需要）
                    if monitor and save_events:
                        try:
                            ef = events_file or os.path.join(
                                out_dir, f"playwright_events_{int(time.time())}.json"
                            )
                            with open(ef, "w", encoding="utf-8") as fh:
                                json.dump(events, fh, ensure_ascii=False, indent=2)
                            log_event(
                                "events_saved", {"path": ef, "count": len(events)}
                            )
                            result["events_path"] = ef
                        except Exception as e:
                            logging.warning("保存 events 失败: %s", e)

                    browser.close()
                    return result

                except Exception:
                    # 在 with 块内捕获异常并尝试保存截图（Playwright 仍然可用）
                    try:
                        ss_path = os.path.join(
                            screenshots_dir,
                            f"inner_err_attempt{attempt}_{int(time.time())}.png",
                        )
                        page.screenshot(path=ss_path)
                        logging.info("在上下文内保存异常截图: %s", ss_path)
                        log_event("inner_exception_screenshot", {"path": ss_path})
                    except Exception as se:
                        logging.warning("在上下文内保存异常截图失败: %s", se)
                    # 重新抛出异常让外层进行重试逻辑
                    raise

        except PlaywrightTimeoutError as e:
            logging.warning(
                "Playwright 超时 (attempt %s/%s): %s", attempt, retries + 1, e
            )
            if monitor:
                log_event("timeout", {"attempt": attempt, "error": str(e)})
            last_exc = e
        except Exception as e:
            logging.warning("运行错误 (attempt %s/%s): %s", attempt, retries + 1, e)
            if monitor:
                log_event("error", {"attempt": attempt, "error": str(e)})
            last_exc = e
            # 异常时截图已在 with 内的内部异常处理处尝试保存，这里不再重复保存

        # 如果还有重试机会，等待并重试
        if attempt <= retries:
            backoff = retry_backoff * (2 ** (attempt - 1))
            logging.info("等待 %ss 后重试...", backoff)
            time.sleep(backoff)

    return {"error": "failed", "detail": str(last_exc)}


def _read_clipboard_text(page=None):
    """
    读取剪贴板文本：优先使用 macOS 的 `pbpaste`，不可用时回退到页面 Clipboard API（如果传入了 `page`）。
    返回字符串或 None。
    """
    # 依次尝试系统命令：macOS(pbpaste)、Windows(PowerShell/pwsh)、Wayland(wl-paste)、X11(xclip/xsel)
    cmds = []
    if shutil.which("pbpaste"):
        cmds.append(["pbpaste"])

    # Windows PowerShell / PowerShell Core
    for pw in ("powershell", "pwsh", "powershell.exe"):
        if shutil.which(pw):
            # -NoProfile 避免加载用户配置，Get-Clipboard -Raw 保留换行
            cmds.append([pw, "-NoProfile", "-Command", "Get-Clipboard -Raw"])
            break

    # Wayland clipboard
    if shutil.which("wl-paste"):
        cmds.append(["wl-paste", "-n"])

    # X11 clipboards
    if shutil.which("xclip"):
        cmds.append(["xclip", "-selection", "clipboard", "-o"])
    if shutil.which("xsel"):
        cmds.append(["xsel", "--clipboard", "--output"])

    for cmd in cmds:
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, check=True)
            txt = p.stdout
            if txt is not None and str(txt).strip() != "":
                return txt
        except Exception:
            continue

    # 回退到页面的 Clipboard API（需要用户手势/权限）
    if page:
        try:
            txt = page.evaluate("() => navigator.clipboard.readText()")
            if txt and str(txt).strip() != "":
                return txt
        except Exception:
            pass

    return None


def save_json(obj, filename, out_dir=DEFAULT_DOWNLOADS_DIR):
    out_dir = os.fspath(ensure_directory(out_dir, DEFAULT_DOWNLOADS_DIR))
    path = os.path.join(out_dir, filename)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="读取配置文件并执行 Playwright 页面点击。",
        epilog=CLICK_CONFIG_HELP,
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument(
        "--config",
        default=DEFAULT_CONFIG_FILE,
        help=f"配置文件路径（默认 {DEFAULT_CONFIG_FILE}）",
    )
    parser.add_argument(
        "--show-config-keys",
        action="store_true",
        help="只打印 config.json 支持的字段说明，不执行点击。",
    )
    args = parser.parse_args(argv)

    if args.show_config_keys:
        print(CLICK_CONFIG_HELP)
        return 0

    # 从 `config.json` 加载运行时配置（若存在），否则使用内置示例默认值
    config = load_project_config(args.config, logger=logging.getLogger(__name__))
    click_config = get_config_section(config, "click", fallback_to_root=True)

    url = click_config.get("url", "http://www.bilibili.com/video/av1056192038")
    headers = click_config.get(
        "headers", {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    )
    cookies = click_config.get(
        "cookies",
        [{"name": "test", "value": "1", "domain": "example.com", "path": "/"}],
    )
    button_selector = click_config.get(
        "button_selector",
        "/html/body/div[2]/div[2]/div[1]/div[3]/div[1]/div/div[4]/div/span/div",
    )
    selector_type = click_config.get("selector_type", "xpath")
    state_file = resolve_configured_path(
        click_config, "state_path", DEFAULT_STORAGE_STATE_FILE
    )
    cookies_txt_file = resolve_configured_path(
        click_config, "cookies_txt", DEFAULT_COOKIES_FILE
    )
    out_dir = resolve_configured_path(click_config, "out_dir", DEFAULT_DOWNLOADS_DIR)
    headless = click_config.get("headless", False)
    screenshot = click_config.get("screenshot", True)
    monitor = click_config.get("monitor", True)
    save_events = click_config.get("save_events", True)
    trace = click_config.get("trace", False)

    res = visit_and_click(
        url,
        button_selector,
        headers=headers,
        cookies=cookies,
        state_path=state_file if os.path.exists(state_file) else None,
        cookies_txt=cookies_txt_file if os.path.exists(cookies_txt_file) else None,
        screenshot=screenshot,
        monitor=monitor,
        save_events=save_events,
        selector_type=selector_type,
        headless=headless,
        out_dir=out_dir,
        trace=trace,
    )
    logging.info("结果: %s", res)
    save_path = save_json(res, f"playwright_result_{int(time.time())}.json", out_dir)
    logging.info("保存到: %s", save_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
