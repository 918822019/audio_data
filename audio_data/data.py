import requests
import urllib.parse
import random
import time
import logging
import json
import os
from faker import Faker
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from audio_data.paths import DEFAULT_DOWNLOADS_DIR, ensure_directory


# ========== 伪装与请求工具 ==========
fake = Faker()
logging.basicConfig(level=logging.INFO)


def random_user_agent():
    ua_list = [
        # Desktop
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3 Safari/605.1.15",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:124.0) Gecko/20100101 Firefox/124.0",
        # Mobile
        "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 Mobile/15E148 Safari/604.1",
        "Mozilla/5.0 (Linux; Android 13; Pixel 6) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36",
    ]
    return random.choice(ua_list)


def random_sec_ch_ua():
    # 更灵活地生成 sec-ch-ua 字段
    templates = [
        '"Not(A:Brand";v="99", "Google Chrome";v="{v}", "Chromium";v="{v}"',
        '"Chromium";v="{v}", "Google Chrome";v="{v}", ".Not/A)Brand";v="99"',
    ]
    v = random.choice([114, 118, 120, 122, 124])
    return random.choice(templates).format(v=v)


def random_referer(keyword):
    encoded = urllib.parse.quote(keyword)
    referers = [
        f"https://search.bilibili.com/all?keyword={encoded}",
        f"https://www.bilibili.com/search?keyword={encoded}",
        f"https://www.bilibili.com/video/{random.randint(1000000,9999999)}",
        "https://www.bilibili.com/",
    ]
    return random.choice(referers)


def random_delay(min_sec=0.5, max_sec=2.5):
    min_delay = max(float(min_sec), 0.0)
    max_delay = max(float(max_sec), 0.0)
    if max_delay < min_delay:
        min_delay, max_delay = max_delay, min_delay
    if max_delay == 0.0:
        return 0.0
    t = random.uniform(min_delay, max_delay)
    time.sleep(t)
    return t


def random_ip():
    return fake.ipv4_public()


def build_headers(keyword):
    ua = random_user_agent()
    headers = {
        "accept": "*/*",
        "accept-language": "zh-CN,zh;q=0.9",
        "origin": "https://search.bilibili.com",
        "referer": random_referer(keyword),
        "sec-ch-ua": random_sec_ch_ua(),
        "sec-ch-ua-mobile": "?0" if "Mobile" not in ua else "?1",
        "sec-ch-ua-platform": (
            '"macOS"'
            if "Macintosh" in ua
            else (
                '"Windows"'
                if "Windows" in ua
                else '"Android"' if "Android" in ua else '"iOS"'
            )
        ),
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-site",
        "user-agent": ua,
        "x-forwarded-for": random_ip(),
    }
    return headers


def get_session(
    retries=3, backoff_factor=0.5, status_forcelist=(429, 500, 502, 503, 504)
):
    session = requests.Session()
    retry = Retry(
        total=retries,
        backoff_factor=backoff_factor,
        status_forcelist=status_forcelist,
        allowed_methods=["GET", "POST"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def pick_proxy(proxy_list):
    # proxy_list 格式示例: ['http://host:port', 'socks5://host:port']
    if not proxy_list:
        return None
    p = random.choice(proxy_list)
    return {"http": p, "https": p}


# 目标 URL
URL = "https://api.bilibili.com/x/web-interface/wbi/search/all/v2"


def build_params(keyword, page=None, page_size=42):
    return {
        "__refresh__": "true",
        "_extra": "",
        "context": "",
        "page": str(page if page is not None else random.randint(1, 3)),
        "page_size": str(page_size),
        "order": "",
        "pubtime_begin_s": "0",
        "pubtime_end_s": "0",
        "duration": "",
        "from_source": "",
        "from_spmid": "333.337",
        "platform": "pc",
        "highlight": "1",
        "single_column": "0",
        "keyword": keyword,
        "qv_id": fake.uuid4(),
        "ad_resource": "5646",
        "source_tag": "3",
        "web_roll_page": "1",
        "web_location": "1430654",
        "w_rid": fake.md5(raw_output=False),
        "wts": str(int(time.time())),
    }


def search_bilibili(
    keyword,
    page=None,
    session=None,
    proxy_list=None,
    cookies=None,
    timeout=10,
    min_delay_seconds=0.3,
    max_delay_seconds=1.5,
):
    session = session or get_session()
    headers = build_headers(keyword)
    params = build_params(keyword, page=page)
    proxies = pick_proxy(proxy_list)

    random_delay(min_delay_seconds, max_delay_seconds)

    try:
        logging.info(
            "请求 %s 参数 page=%s 使用代理=%s", URL, params.get("page"), bool(proxies)
        )
        resp = session.get(
            URL,
            params=params,
            headers=headers,
            cookies=cookies or {},
            timeout=timeout,
            proxies=proxies,
        )
        resp.raise_for_status()
        data = resp.json()
        return data
    except requests.exceptions.RequestException as e:
        logging.warning("请求异常：%s", e)
        return {"error": str(e)}
    except ValueError as e:
        logging.warning("JSON 解析错误：%s", e)
        return {"error": "invalid_json"}


def save_result_to_json(result, keyword, out_dir=DEFAULT_DOWNLOADS_DIR):
    out_dir = os.fspath(ensure_directory(out_dir, DEFAULT_DOWNLOADS_DIR))
    try:
        filename = f"bilibili_search_{keyword}_{int(time.time())}.json"
        path = os.path.join(out_dir, filename)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        logging.info("已保存结果到 %s", path)
        return path
    except Exception as e:
        logging.warning("保存 JSON 失败：%s", e)
        return None


if __name__ == "__main__":
    # 简单演示
    keyword = "少御"
    session = get_session()
    # 可选代理池示例：['http://127.0.0.1:8080', 'socks5://127.0.0.1:1080']
    proxy_pool = None
    res = search_bilibili(keyword, session=session, proxy_list=proxy_pool)
    # 保存原始返回 JSON
    save_result_to_json(res, keyword, out_dir="downloads")
    if res.get("code") == 0:
        logging.info("搜索成功")
        results = res.get("data", {}).get("result", [])
        logging.info("找到 %s 类结果", len(results))
    else:
        logging.info("返回: %s", res)
