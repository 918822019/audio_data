"""Pipeline: 搜索 -> 进入页面提取媒体 URL -> 下载。

设计原则：
- 使用 `audio_data.data.search_bilibili` 执行搜索，收集页面 URL
- 使用 `yt-dlp -j` 提取页面的媒体信息（formats），挑选最优 video/audio URL 供展示
- 调用 `audio_data.downloader.download_urls`（将页面列表写入临时文件）执行实际下载

该模块既提供可编程 API，也提供简单 CLI（可通过 run_pipeline.py 调用）。
"""

from __future__ import annotations

import json
import logging
import subprocess
import tempfile
import os
import time
import concurrent.futures
import argparse
from typing import Any, List, Dict, Optional, Tuple

from audio_data import data as search_module
from audio_data import downloader
from audio_data.paths import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_COOKIES_FILE,
    DEFAULT_DOWNLOADS_DIR,
    DEFAULT_STATE_DIR,
    resolve_path,
)
from audio_data.project_config import (
    get_config_label_groups,
    get_config_section,
    get_config_value,
    load_project_config,
    merge_config_sections,
    normalize_label_groups,
    normalize_label_key,
    resolve_configured_path_value,
)

logger = logging.getLogger(__name__)
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)
# 日志说明：如果外部没有配置 logger handlers，使用基础配置（INFO）。
# 这样在作为脚本直接运行时能看到进度输出，作为库导入时不会干扰外部日志设置。


PIPELINE_CONFIG_HELP = """config.json 建议拆为 query + rate_control + pipeline 三段：
query 段共享字段：
    labels                     推荐一关键词一 label，也兼容 {label, keywords} 分组
    keyword / keywords         旧写法，未配置 labels 时仍可兼容
    pages                      搜索页数
    search_delay_min_seconds   每次搜索请求前的最小等待秒数
    search_delay_max_seconds   每次搜索请求前的最大等待秒数
    extract_delay_seconds      顺序提取媒体信息时的每条等待秒数
    allow_network_concurrency  是否允许并发网络请求

rate_control 段共享字段：
    limit_rate                 yt-dlp 限速值
    sleep_interval             yt-dlp 下载前等待秒数
    max_sleep_interval         yt-dlp 最大随机等待秒数

pipeline 段专属字段：
    output                     下载输出目录
    download                   是否执行下载
    yt_dlp_cmd                 yt-dlp 可执行文件名或路径
    batch_size                 每批处理的页面数
    extract_workers            并发提取线程数
    download_workers           并发下载线程数
    mode                       separate / audio / video
    cookies_file               cookies 文件路径
    use_add_header_fallback    是否使用 --add-header 回退
    require_cookies_for_video  视频是否强制要求 cookies
    require_cookies_for_audio  音频是否强制要求 cookies
    record_dir                 下载记录目录
    extra_args                 额外 yt-dlp 参数列表
"""


def _dedupe_keywords(keywords: List[str]) -> List[str]:
    deduped: List[str] = []
    seen: set[str] = set()
    for keyword in keywords:
        if keyword in seen:
            continue
        seen.add(keyword)
        deduped.append(keyword)
    return deduped


def _collect_group_page_urls(keyword_results: List[Dict[str, Any]]) -> List[str]:
    collected: List[str] = []
    seen_urls: set[str] = set()
    for keyword_result in keyword_results:
        for page_url in keyword_result.get("page_urls") or []:
            if page_url in seen_urls:
                continue
            seen_urls.add(page_url)
            collected.append(page_url)
    return collected


def _extract_page_url_from_item(d: dict) -> Optional[str]:
    """从搜索结果项的 data dict 中尝试提取页面 URL（尽可能多的候选字段）。"""
    if not isinstance(d, dict):
        return None
    # 常见字段（按优先级）
    # 说明：不同接口/结果结构使用的字段名称不同，尽量枚举常见字段以提高命中率。
    for k in (
        "arcurl",
        "arc_url",
        "url",
        "link",
        "uri",
        "short_link",
        "short_link_v2",
        "page_url",
    ):
        v = d.get(k)
        if v:
            return v
    # bvid / aid / id -> 构造常见 B 站视频地址
    bvid = d.get("bvid") or d.get("bv")
    if bvid:
        return f"https://www.bilibili.com/video/{bvid}"
    aid = d.get("aid") or d.get("id")
    if aid:
        try:
            # 有些接口返回 numeric id
            return f"https://www.bilibili.com/video/av{aid}"
        except Exception:
            pass
    return None


# end _extract_page_url_from_item


def search_page_urls(
    keyword: str,
    pages: int = 1,
    session=None,
    proxy_list=None,
    cookies=None,
    search_delay_min_seconds: float = 0.3,
    search_delay_max_seconds: float = 1.5,
) -> List[str]:
    """基于关键字搜索多个页，返回去重后的页面 URL 列表。"""
    # `urls` 临时保存所有发现的页面链接；后续通过去重保持原始顺序
    urls: List[str] = []
    for p in range(1, max(1, pages) + 1):
        try:
            res = search_module.search_bilibili(
                keyword,
                page=p,
                session=session,
                proxy_list=proxy_list,
                cookies=cookies,
                min_delay_seconds=search_delay_min_seconds,
                max_delay_seconds=search_delay_max_seconds,
            )
        except Exception as e:
            # 若某页请求出错，记录并继续下一页，保证整体流程健壮性
            logger.warning("搜索页 %s 出错: %s", p, e)
            continue
        if not isinstance(res, dict):
            continue
        if res.get("error"):
            logger.warning("搜索返回错误: %s", res.get("error"))
            continue
        results = res.get("data", {}).get("result", [])
        for item in results:
            data_list = item.get("data") if isinstance(item, dict) else None
            if not isinstance(data_list, list):
                continue
            for d in data_list:
                url = _extract_page_url_from_item(d)
                if url:
                    urls.append(url)
    # 去重并保持顺序
    seen = set()
    dedup: List[str] = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            dedup.append(u)
    return dedup


# search_page_urls end


def _choose_best_video_and_audio(
    formats: List[dict],
) -> Tuple[Optional[dict], Optional[dict]]:
    best_video = None
    best_audio = None

    # 视频候选：vcodec != 'none'
    vids = [f for f in formats if f.get("vcodec") and f.get("vcodec") != "none"]
    # 首选 video-only（acodec == 'none'），否则选择最高分辨率
    video_only = [f for f in vids if not f.get("acodec") or f.get("acodec") == "none"]
    candidates = video_only or vids
    if candidates:
        # 选择最高分辨率的视频流作为最佳视频，优先 video-only（便于单独合成或下载），
        # 若无法区分则按 height 最大选择。
        def _height(f):
            try:
                return int(f.get("height") or 0)
            except Exception:
                return 0

        best_video = max(candidates, key=_height)

    # 音频候选：acodec != 'none'
    auds = [f for f in formats if f.get("acodec") and f.get("acodec") != "none"]
    if auds:
        # 音频流按平均比特率(abr/tbr)选择质量最高的流
        def _abr(f):
            try:
                return float(f.get("abr") or f.get("tbr") or 0.0)
            except Exception:
                return 0.0

        best_audio = max(auds, key=_abr)

    return best_video, best_audio


# _choose_best_video_and_audio end


def extract_media_info(
    page_url: str, yt_dlp_cmd: str = "yt-dlp", timeout: int = 30
) -> Dict:
    """使用 `yt-dlp -j` 提取页面媒体信息，返回包含 title、best_video/url、best_audio/url 的字典。

    若 -j 失败，会尝试 `yt-dlp -g` 作为回退并把第一条 URL 当作媒体 URL。
    """
    info = {
        "page_url": page_url,
        "title": None,
        "best_video_url": None,
        "best_audio_url": None,
        "raw": None,
    }
    try:
        # 使用 yt-dlp 的 JSON 输出模式获取完整的 media info（包含 formats 列表）
        proc = subprocess.run(
            [yt_dlp_cmd, "-j", page_url],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        out = proc.stdout.strip() if proc.stdout else ""
        if proc.returncode == 0 and out:
            # yt-dlp -j 可能输出多行 JSON（playlist），我们取第一行
            first_line = next((l for l in out.splitlines() if l.strip()), "")
            if first_line:
                j = json.loads(first_line)
                info["raw"] = j
                info["title"] = j.get("title")
                formats = j.get("formats") or []
                v, a = _choose_best_video_and_audio(formats)
                if v:
                    info["best_video_url"] = v.get("url")
                if a:
                    info["best_audio_url"] = a.get("url")
                return info
        # 回退：尝试 -g 获取直接媒体 URL 列表
        # 若 -j 无法得到可用信息（例如某些页面被限制），回退到 -g 获取媒体直链（若 yt-dlp 支持）
        proc2 = subprocess.run(
            [yt_dlp_cmd, "-g", page_url],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        out2 = proc2.stdout.strip() if proc2.stdout else ""
        if proc2.returncode == 0 and out2:
            lines = [l for l in out2.splitlines() if l.strip()]
            if lines:
                info["best_video_url"] = lines[0]
                if len(lines) > 1:
                    info["best_audio_url"] = lines[1]
                return info
        logger.warning(
            "无法从 %s 提取媒体信息（yt-dlp 返回码 %s / %s）",
            page_url,
            proc.returncode,
            proc2.returncode,
        )
        return info
    except Exception as e:
        # 捕获任何子进程或解析错误，返回空 info 以便上层继续处理
        logger.warning("提取媒体信息时出错 %s: %s", page_url, e)
        return info


def pipeline_search_extract_download(
    keyword: str,
    pages: int = 1,
    search_delay_min_seconds: float = 0.3,
    search_delay_max_seconds: float = 1.5,
    extract_delay_seconds: float = 0.0,
    output_dir: str = DEFAULT_DOWNLOADS_DIR,
    yt_dlp_cmd: str = "yt-dlp",
    download: bool = True,
    downloader_kwargs: Optional[dict] = None,
    batch_size: int = 10,
    extract_workers: int = 5,
    download_workers: int = 4,
    limit_rate: str = "1M",
    sleep_interval: float = 3.0,
    max_sleep_interval: float = 6.0,
    allow_network_concurrency: bool = False,
    label: Optional[str] = None,
    label_key: Optional[str] = None,
) -> Dict:
    """主流水线（并发提取 + 并发下载）：搜索 -> 分批并发提取 -> 提取后并发下载。

    参数:
    - batch_size: 每批处理的页面数
    - extract_workers: 每批并发提取的线程数
    - download_workers: 每批并发下载的线程数
    - limit_rate: 传给 `yt-dlp --limit-rate` 的限速值（例如 '1M'）

    返回字典包含: page_urls 列表, extracted_info 列表, download_result（包含 processed/succeeded）
    """
    downloader_kwargs = downloader_kwargs or {}
    output_dir = os.fspath(resolve_path(output_dir, DEFAULT_DOWNLOADS_DIR))
    label_value = label or keyword
    label_path_key = label_key or normalize_label_key(label_value)

    # 搜索页面 URL（去重并保持顺序）
    page_urls = search_page_urls(
        keyword,
        pages=pages,
        search_delay_min_seconds=search_delay_min_seconds,
        search_delay_max_seconds=search_delay_max_seconds,
    )
    logger.info("从搜索中得到 %s 个页面", len(page_urls))

    # 解析并准备 cookies / 额外参数
    cookies_file = downloader_kwargs.get("cookies_file", DEFAULT_COOKIES_FILE)
    cookies_source = DEFAULT_COOKIES_FILE if cookies_file is None else cookies_file
    if cookies_source and not downloader.looks_like_cookie_header(cookies_source):
        cookies_source = os.fspath(resolve_path(cookies_source, DEFAULT_COOKIES_FILE))
    use_add_header = downloader_kwargs.get("use_add_header_fallback", False)
    netscape_cookies, cookie_header, tmp_flag = downloader.prepare_cookies_for_yt_dlp(
        cookies_source, use_add_header
    )
    cookies_available = bool(netscape_cookies or cookie_header)

    # 下载记录文件路径
    # 默认将记录文件放在仓库下的 `state/` 目录，避免污染根目录
    record_dir = os.fspath(
        resolve_path(
            downloader_kwargs.get("record_dir", DEFAULT_STATE_DIR),
            DEFAULT_STATE_DIR,
        )
    )
    os.makedirs(record_dir, exist_ok=True)
    downloaded_both = os.path.join(record_dir, downloader.DEFAULT_DOWNLOADED_BOTH)
    downloaded_video = os.path.join(record_dir, downloader.DEFAULT_DOWNLOADED_VIDEO)
    downloaded_audio = os.path.join(record_dir, downloader.DEFAULT_DOWNLOADED_AUDIO)
    failed_all = os.path.join(record_dir, downloader.DEFAULT_FAILED_ALL)
    failed_video = os.path.join(record_dir, downloader.DEFAULT_FAILED_VIDEO)
    failed_audio = os.path.join(record_dir, downloader.DEFAULT_FAILED_AUDIO)

    # common extra args: 优先使用用户传入的，否则设置默认限速为 limit_rate
    common_extra_args = downloader.build_rate_control_args(
        list(downloader_kwargs.get("common_extra_args") or []),
        limit_rate=limit_rate,
        sleep_interval=sleep_interval,
        max_sleep_interval=max_sleep_interval,
    )

    extracted: List[Dict] = []
    processed = 0
    succeeded = 0

    # helper: 下载单个页面（video/audio 按 mode 分别下载）
    def _download_single(info: dict, mode: str = "separate") -> Tuple[str, bool]:
        nonlocal succeeded, processed
        page_url = info.get("page_url")
        processed += 1
        video_ok = True
        audio_ok = True

        # VIDEO
        if mode in ("separate", "video"):
            # 检查是否需要 cookies
            require_video = bool(
                downloader_kwargs.get("require_cookies_for_video", True)
            )
            if require_video and not cookies_available:
                logger.error(
                    "跳过 video 下载（需要 cookies，但未检测到有效 cookies）: %s",
                    page_url,
                )
                video_ok = False
                downloader.append_line(failed_video, page_url)
            else:
                cmd = [yt_dlp_cmd, "-f", "bestvideo", "-P", output_dir, page_url]
                if netscape_cookies:
                    cmd.extend(["--cookies", netscape_cookies])
                elif cookie_header:
                    cmd.extend(["--add-header", f"Cookie: {cookie_header}"])
                if common_extra_args:
                    cmd.extend(common_extra_args)
                video_ok = downloader.run_yt_dlp(cmd)
                if video_ok:
                    downloader.append_line(downloaded_video, page_url)
                else:
                    downloader.append_line(failed_video, page_url)

        # AUDIO
        if mode in ("separate", "audio"):
            require_audio = bool(
                downloader_kwargs.get("require_cookies_for_audio", True)
            )
            if require_audio and not cookies_available:
                logger.error(
                    "跳过 audio 下载（需要 cookies，但未检测到有效 cookies）: %s",
                    page_url,
                )
                audio_ok = False
                downloader.append_line(failed_audio, page_url)
            else:
                cmd = [yt_dlp_cmd, "-f", "bestaudio", "-P", output_dir, page_url]
                if netscape_cookies:
                    cmd.extend(["--cookies", netscape_cookies])
                elif cookie_header:
                    cmd.extend(["--add-header", f"Cookie: {cookie_header}"])
                if common_extra_args:
                    cmd.extend(common_extra_args)
                audio_ok = downloader.run_yt_dlp(cmd)
                if audio_ok:
                    downloader.append_line(downloaded_audio, page_url)
                else:
                    downloader.append_line(failed_audio, page_url)

        if video_ok and audio_ok:
            downloader.append_line(downloaded_both, page_url)
            logger.info("标记已完成（both）: %s", page_url)
            succeeded += 1
            return (page_url, True)
        else:
            downloader.append_line(failed_all, page_url)
            logger.info("标记失败（failed_all）: %s", page_url)
            return (page_url, False)

    # 分批处理：先并发提取，再并发下载（每批）
    def _chunks(lst: List[str], n: int):
        for i in range(0, len(lst), n):
            yield lst[i : i + n]

    mode = downloader_kwargs.get("mode", "separate")
    for batch in _chunks(page_urls, batch_size):
        logger.info("处理新批次，包含 %s 个页面", len(batch))
        # 根据 allow_network_concurrency 决定是否使用并发
        batch_infos: List[Dict] = []
        if allow_network_concurrency:
            # 并发提取
            with concurrent.futures.ThreadPoolExecutor(
                max_workers=extract_workers
            ) as ex:
                futs = {ex.submit(extract_media_info, u, yt_dlp_cmd): u for u in batch}
                for fut in concurrent.futures.as_completed(futs):
                    try:
                        info = fut.result()
                    except Exception as e:
                        logger.warning("提取子任务出错: %s", e)
                        info = {
                            "page_url": futs[fut],
                            "title": None,
                            "best_video_url": None,
                            "best_audio_url": None,
                        }
                    logger.info(
                        "提取: %s -> video=%s audio=%s",
                        info.get("page_url"),
                        info.get("best_video_url"),
                        info.get("best_audio_url"),
                    )
                    info["keyword"] = keyword
                    info["label"] = label_value
                    info["label_key"] = label_path_key
                    extracted.append(info)
                    batch_infos.append(info)
        else:
            # 顺序提取（不并发网络请求）
            for index, u in enumerate(batch):
                try:
                    if extract_delay_seconds > 0 and index > 0:
                        time.sleep(extract_delay_seconds)
                    info = extract_media_info(u, yt_dlp_cmd)
                except Exception as e:
                    logger.warning("提取失败: %s -> %s", u, e)
                    info = {
                        "page_url": u,
                        "title": None,
                        "best_video_url": None,
                        "best_audio_url": None,
                    }
                logger.info(
                    "提取: %s -> video=%s audio=%s",
                    info.get("page_url"),
                    info.get("best_video_url"),
                    info.get("best_audio_url"),
                )
                info["keyword"] = keyword
                info["label"] = label_value
                info["label_key"] = label_path_key
                extracted.append(info)
                batch_infos.append(info)

        # 提取后立即下载（避免签名过期）——根据 allow_network_concurrency 决定是否并发
        if download and batch_infos:
            if allow_network_concurrency:
                with concurrent.futures.ThreadPoolExecutor(
                    max_workers=download_workers
                ) as dex:
                    dl_futs = {
                        dex.submit(_download_single, info, mode): info
                        for info in batch_infos
                    }
                    for fut in concurrent.futures.as_completed(dl_futs):
                        try:
                            url, ok = fut.result()
                            logger.info("下载完成: %s -> %s", url, ok)
                        except Exception as e:
                            info = dl_futs[fut]
                            logger.warning(
                                "下载子任务失败: %s -> %s", info.get("page_url"), e
                            )
            else:
                for info in batch_infos:
                    try:
                        url, ok = _download_single(info, mode)
                        logger.info("下载完成: %s -> %s", url, ok)
                    except Exception as e:
                        logger.warning(
                            "下载子任务失败: %s -> %s", info.get("page_url"), e
                        )

    # 清理临时 cookies 文件（若创建）
    if tmp_flag and netscape_cookies and os.path.exists(netscape_cookies):
        try:
            os.remove(netscape_cookies)
            logger.info("已删除临时 cookies 文件: %s", netscape_cookies)
        except Exception as e:
            logger.warning("删除临时 cookies 文件时出错: %s", e)

    logger.info("全部处理完成。成功 %s / %s", succeeded, processed)
    return {
        "label": label_value,
        "label_key": label_path_key,
        "keyword": keyword,
        "output_dir": output_dir,
        "record_dir": record_dir,
        "page_urls": page_urls,
        "extracted": extracted,
        "download_result": {"processed": processed, "succeeded": succeeded},
    }


def pipeline_search_extract_download_for_label_groups(
    label_groups: List[Dict[str, Any]],
    pages: int = 1,
    search_delay_min_seconds: float = 0.3,
    search_delay_max_seconds: float = 1.5,
    extract_delay_seconds: float = 0.0,
    output_dir: str = DEFAULT_DOWNLOADS_DIR,
    yt_dlp_cmd: str = "yt-dlp",
    download: bool = True,
    downloader_kwargs: Optional[dict] = None,
    batch_size: int = 10,
    extract_workers: int = 5,
    download_workers: int = 4,
    limit_rate: str = "1M",
    sleep_interval: float = 3.0,
    max_sleep_interval: float = 6.0,
    allow_network_concurrency: bool = False,
) -> Dict:
    normalized_groups = normalize_label_groups(label_groups)
    base_output_dir = os.fspath(resolve_path(output_dir, DEFAULT_DOWNLOADS_DIR))
    base_downloader_kwargs = dict(downloader_kwargs or {})
    base_record_dir = os.fspath(
        resolve_path(
            base_downloader_kwargs.get("record_dir", DEFAULT_STATE_DIR),
            DEFAULT_STATE_DIR,
        )
    )
    organize_by_label = len(normalized_groups) > 1 or any(
        len(group.get("keywords") or []) > 1 for group in normalized_groups
    )

    results: List[Dict[str, Any]] = []
    total_page_urls = 0
    total_processed = 0
    total_succeeded = 0

    for index, group in enumerate(normalized_groups, start=1):
        label = group["label"]
        label_key = group["label_key"]
        keywords = _dedupe_keywords(group.get("keywords") or [])
        group_output_dir = (
            os.path.join(base_output_dir, label_key)
            if organize_by_label
            else base_output_dir
        )
        group_record_dir = (
            os.path.join(base_record_dir, label_key)
            if organize_by_label
            else base_record_dir
        )
        group_downloader_kwargs = dict(base_downloader_kwargs)
        group_downloader_kwargs["record_dir"] = group_record_dir
        keyword_results: List[Dict[str, Any]] = []

        logger.info(
            "开始处理标签 [%s/%s]: %s（%s 个关键词）",
            index,
            len(normalized_groups),
            label,
            len(keywords),
        )
        for keyword in keywords:
            result = pipeline_search_extract_download(
                keyword=keyword,
                pages=pages,
                search_delay_min_seconds=search_delay_min_seconds,
                search_delay_max_seconds=search_delay_max_seconds,
                extract_delay_seconds=extract_delay_seconds,
                output_dir=group_output_dir,
                yt_dlp_cmd=yt_dlp_cmd,
                download=download,
                downloader_kwargs=group_downloader_kwargs,
                batch_size=batch_size,
                extract_workers=extract_workers,
                download_workers=download_workers,
                limit_rate=limit_rate,
                sleep_interval=sleep_interval,
                max_sleep_interval=max_sleep_interval,
                allow_network_concurrency=allow_network_concurrency,
                label=label,
                label_key=label_key,
            )
            keyword_results.append(result)

        group_download_result = {
            "processed": sum(
                int((item.get("download_result") or {}).get("processed") or 0)
                for item in keyword_results
            ),
            "succeeded": sum(
                int((item.get("download_result") or {}).get("succeeded") or 0)
                for item in keyword_results
            ),
        }
        group_page_urls = _collect_group_page_urls(keyword_results)
        label_result = {
            "label": label,
            "label_key": label_key,
            "keywords": keywords,
            "output_dir": group_output_dir,
            "record_dir": group_record_dir,
            "page_urls": group_page_urls,
            "keyword_results": keyword_results,
            "download_result": group_download_result,
        }
        results.append(label_result)
        total_page_urls += len(group_page_urls)
        total_processed += group_download_result["processed"]
        total_succeeded += group_download_result["succeeded"]

    return {
        "labels": normalized_groups,
        "results": results,
        "summary": {
            "total_labels": len(normalized_groups),
            "total_keywords": sum(
                len(group.get("keywords") or []) for group in normalized_groups
            ),
            "total_page_urls": total_page_urls,
            "download_result": {
                "processed": total_processed,
                "succeeded": total_succeeded,
            },
        },
    }


def pipeline_search_extract_download_for_keywords(
    keywords: List[str],
    pages: int = 1,
    search_delay_min_seconds: float = 0.3,
    search_delay_max_seconds: float = 1.5,
    extract_delay_seconds: float = 0.0,
    output_dir: str = DEFAULT_DOWNLOADS_DIR,
    yt_dlp_cmd: str = "yt-dlp",
    download: bool = True,
    downloader_kwargs: Optional[dict] = None,
    batch_size: int = 10,
    extract_workers: int = 5,
    download_workers: int = 4,
    limit_rate: str = "1M",
    sleep_interval: float = 3.0,
    max_sleep_interval: float = 6.0,
    allow_network_concurrency: bool = False,
) -> Dict:
    return pipeline_search_extract_download_for_label_groups(
        normalize_label_groups(keywords),
        pages=pages,
        search_delay_min_seconds=search_delay_min_seconds,
        search_delay_max_seconds=search_delay_max_seconds,
        extract_delay_seconds=extract_delay_seconds,
        output_dir=output_dir,
        yt_dlp_cmd=yt_dlp_cmd,
        download=download,
        downloader_kwargs=downloader_kwargs,
        batch_size=batch_size,
        extract_workers=extract_workers,
        download_workers=download_workers,
        limit_rate=limit_rate,
        sleep_interval=sleep_interval,
        max_sleep_interval=max_sleep_interval,
        allow_network_concurrency=allow_network_concurrency,
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Pipeline: 搜索 -> 提取媒体 URL -> 下载。支持从 config.json 的 pipeline 段读取默认参数。",
        epilog=PIPELINE_CONFIG_HELP,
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
        help="只打印 pipeline 段支持的配置键，不执行命令。",
    )
    # 基本参数
    parser.add_argument(
        "--keyword",
        "-k",
        action="append",
        help="搜索关键词，可重复传入多次。",
    )
    parser.add_argument("--pages", "-p", type=int, help="搜索页数")
    parser.add_argument(
        "--output",
        "-o",
        help=f"下载目录（默认 {DEFAULT_DOWNLOADS_DIR}）",
    )
    parser.add_argument(
        "--search-delay-min-seconds",
        type=float,
        help="每次搜索请求前的最小等待秒数",
    )
    parser.add_argument(
        "--search-delay-max-seconds",
        type=float,
        help="每次搜索请求前的最大等待秒数",
    )
    parser.add_argument(
        "--extract-delay-seconds",
        type=float,
        help="顺序提取媒体信息时，每条之间的等待秒数",
    )
    download_group = parser.add_mutually_exclusive_group()
    download_group.add_argument(
        "--download",
        dest="download",
        action="store_true",
        default=argparse.SUPPRESS,
        help="执行下载（覆盖配置文件中的 download）。",
    )
    download_group.add_argument(
        "--no-download",
        dest="download",
        action="store_false",
        default=argparse.SUPPRESS,
        help="仅提取媒体 URL，不下载。",
    )
    parser.add_argument(
        "--yt-dlp-cmd",
        help="yt-dlp 可执行文件名或路径",
    )
    concurrency_group = parser.add_mutually_exclusive_group()
    concurrency_group.add_argument(
        "--allow-network-concurrency",
        dest="allow_network_concurrency",
        action="store_true",
        default=argparse.SUPPRESS,
        help="允许并发网络请求。",
    )
    concurrency_group.add_argument(
        "--no-allow-network-concurrency",
        dest="allow_network_concurrency",
        action="store_false",
        default=argparse.SUPPRESS,
        help="禁用并发网络请求。",
    )

    # 进阶参数（暴露给脚本）
    parser.add_argument("--batch-size", type=int, help="每批处理的页面数")
    parser.add_argument("--extract-workers", type=int, help="并发提取线程数")
    parser.add_argument("--download-workers", type=int, help="并发下载线程数")
    parser.add_argument("--limit-rate", help="yt-dlp 限速参数（例如 '1M'）")
    parser.add_argument(
        "--sleep-interval",
        type=float,
        help="yt-dlp 下载前固定等待秒数",
    )
    parser.add_argument(
        "--max-sleep-interval",
        type=float,
        help="yt-dlp 下载前最大随机等待秒数",
    )
    parser.add_argument(
        "--mode",
        choices=["separate", "audio", "video"],
        help="下载模式：separate（分别下载 video/audio，默认）、audio、video",
    )

    # cookies / downloader 相关
    parser.add_argument(
        "--cookies-file",
        help="Cookie 文件路径（或包含 Cookie header 的文件）",
    )
    add_header_group = parser.add_mutually_exclusive_group()
    add_header_group.add_argument(
        "--use-add-header-fallback",
        dest="use_add_header_fallback",
        action="store_true",
        default=argparse.SUPPRESS,
        help="当无法生成 netscape cookie 文件时，使用 --add-header 回退。",
    )
    add_header_group.add_argument(
        "--no-use-add-header-fallback",
        dest="use_add_header_fallback",
        action="store_false",
        default=argparse.SUPPRESS,
        help="禁用 --add-header 回退。",
    )
    video_cookie_group = parser.add_mutually_exclusive_group()
    video_cookie_group.add_argument(
        "--require-cookies-for-video",
        dest="require_cookies_for_video",
        action="store_true",
        default=argparse.SUPPRESS,
        help="视频下载强制要求 cookies。",
    )
    video_cookie_group.add_argument(
        "--no-require-cookies-for-video",
        dest="require_cookies_for_video",
        action="store_false",
        default=argparse.SUPPRESS,
        help="允许在没有 cookies 的情况下下载 video。",
    )
    audio_cookie_group = parser.add_mutually_exclusive_group()
    audio_cookie_group.add_argument(
        "--require-cookies-for-audio",
        dest="require_cookies_for_audio",
        action="store_true",
        default=argparse.SUPPRESS,
        help="音频下载强制要求 cookies。",
    )
    audio_cookie_group.add_argument(
        "--no-require-cookies-for-audio",
        dest="require_cookies_for_audio",
        action="store_false",
        default=argparse.SUPPRESS,
        help="允许在没有 cookies 的情况下下载 audio。",
    )
    parser.add_argument(
        "--record-dir",
        help=f"保存下载/失败记录的目录（默认 {DEFAULT_STATE_DIR}）",
    )
    parser.add_argument(
        "--extra-arg",
        action="append",
        dest="extra_args",
        default=argparse.SUPPRESS,
        help="传递给 yt-dlp 的额外参数（可多次传入）",
    )

    parsed_args = vars(parser.parse_args(argv))
    if parsed_args.pop("show_config_keys"):
        print(PIPELINE_CONFIG_HELP)
        return 0

    config = load_project_config(parsed_args.pop("config"), logger=logger)
    shared_query_config = get_config_section(config, "query")
    shared_rate_control_config = get_config_section(config, "rate_control")
    command_config = merge_config_sections(
        shared_query_config,
        shared_rate_control_config,
        get_config_section(config, "pipeline"),
    )

    label_groups = get_config_label_groups(parsed_args, command_config)
    if not label_groups:
        parser.error(
            "必须通过 --keyword（可重复）或 config.json 的 query.labels / query.keywords / pipeline.keywords 提供搜索配置。"
        )

    pages = get_config_value(parsed_args, command_config, "pages", 1)
    search_delay_min_seconds = get_config_value(
        parsed_args,
        command_config,
        "search_delay_min_seconds",
        0.3,
    )
    search_delay_max_seconds = get_config_value(
        parsed_args,
        command_config,
        "search_delay_max_seconds",
        1.5,
    )
    extract_delay_seconds = get_config_value(
        parsed_args,
        command_config,
        "extract_delay_seconds",
        0.0,
    )
    output = resolve_configured_path_value(
        parsed_args,
        command_config,
        "output",
        DEFAULT_DOWNLOADS_DIR,
    )

    download = get_config_value(parsed_args, command_config, "download", True)
    yt_dlp_cmd = get_config_value(parsed_args, command_config, "yt_dlp_cmd", "yt-dlp")
    allow_network_concurrency = get_config_value(
        parsed_args,
        command_config,
        "allow_network_concurrency",
        False,
    )
    batch_size = get_config_value(parsed_args, command_config, "batch_size", 10)
    extract_workers = get_config_value(
        parsed_args,
        command_config,
        "extract_workers",
        5,
    )
    download_workers = get_config_value(
        parsed_args,
        command_config,
        "download_workers",
        4,
    )
    limit_rate = get_config_value(parsed_args, command_config, "limit_rate", "1M")
    sleep_interval = get_config_value(
        parsed_args,
        command_config,
        "sleep_interval",
        3.0,
    )
    max_sleep_interval = get_config_value(
        parsed_args,
        command_config,
        "max_sleep_interval",
        6.0,
    )
    mode = get_config_value(parsed_args, command_config, "mode", "separate")
    cookies_file = resolve_configured_path_value(
        parsed_args,
        command_config,
        "cookies_file",
        DEFAULT_COOKIES_FILE,
    )
    use_add_header_fallback = get_config_value(
        parsed_args,
        command_config,
        "use_add_header_fallback",
        False,
    )
    require_cookies_for_video = get_config_value(
        parsed_args,
        command_config,
        "require_cookies_for_video",
        True,
    )
    require_cookies_for_audio = get_config_value(
        parsed_args,
        command_config,
        "require_cookies_for_audio",
        True,
    )
    record_dir = resolve_configured_path_value(
        parsed_args,
        command_config,
        "record_dir",
        DEFAULT_STATE_DIR,
    )
    extra_args = get_config_value(parsed_args, command_config, "extra_args", [])
    extra_args = list(extra_args or [])

    # 汇总传递给 downloader 的 kwargs
    downloader_kwargs: Dict = {
        "cookies_file": cookies_file,
        "use_add_header_fallback": bool(use_add_header_fallback),
        "require_cookies_for_video": bool(require_cookies_for_video),
        "require_cookies_for_audio": bool(require_cookies_for_audio),
        "record_dir": record_dir,
        "mode": mode,
    }
    if extra_args:
        downloader_kwargs["common_extra_args"] = extra_args

    total_keywords = sum(len(group.get("keywords") or []) for group in label_groups)
    if total_keywords == 1 and len(label_groups) == 1:
        label_group = label_groups[0]
        res = pipeline_search_extract_download(
            keyword=label_group["keywords"][0],
            pages=pages,
            search_delay_min_seconds=search_delay_min_seconds,
            search_delay_max_seconds=search_delay_max_seconds,
            extract_delay_seconds=extract_delay_seconds,
            output_dir=output,
            yt_dlp_cmd=yt_dlp_cmd,
            download=bool(download),
            allow_network_concurrency=bool(allow_network_concurrency),
            batch_size=batch_size,
            extract_workers=extract_workers,
            download_workers=download_workers,
            limit_rate=limit_rate,
            sleep_interval=sleep_interval,
            max_sleep_interval=max_sleep_interval,
            downloader_kwargs=downloader_kwargs,
            label=label_group["label"],
            label_key=label_group["label_key"],
        )
        logger.info(
            "流水线完成：搜索到 %s 页面，提取 %s 条记录",
            len(res.get("page_urls") or []),
            len(res.get("extracted") or []),
        )
        return 0

    res = pipeline_search_extract_download_for_label_groups(
        label_groups=label_groups,
        pages=pages,
        search_delay_min_seconds=search_delay_min_seconds,
        search_delay_max_seconds=search_delay_max_seconds,
        extract_delay_seconds=extract_delay_seconds,
        output_dir=output,
        yt_dlp_cmd=yt_dlp_cmd,
        download=bool(download),
        allow_network_concurrency=bool(allow_network_concurrency),
        batch_size=batch_size,
        extract_workers=extract_workers,
        download_workers=download_workers,
        limit_rate=limit_rate,
        sleep_interval=sleep_interval,
        max_sleep_interval=max_sleep_interval,
        downloader_kwargs=downloader_kwargs,
    )

    summary = res.get("summary") or {}
    download_summary = summary.get("download_result") or {}
    logger.info(
        "标签流水线完成：标签 %s 个，关键词 %s 个，搜索到 %s 页面，下载成功 %s / %s",
        summary.get("total_labels", len(label_groups)),
        summary.get("total_keywords", total_keywords),
        summary.get("total_page_urls", 0),
        download_summary.get("succeeded", 0),
        download_summary.get("processed", 0),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
