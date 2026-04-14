"""audio_data.downloader

可复用的 yt-dlp 批量下载模块（从 notebook 中抽取）。

提供的函数：
- `download_urls(...)`：主下载逻辑
- `prepare_cookies_for_yt_dlp(...)` 等辅助函数

用法示例：
    python -m audio_data.downloader --urls state/bilibili_urls.txt --output downloads

"""

from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
import time
import sys
import logging
from typing import Optional, Tuple, List

from audio_data.paths import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_COOKIES_FILE,
    DEFAULT_DOWNLOADS_DIR,
    DEFAULT_STATE_DIR,
    DEFAULT_URL_LIST_FILE,
    resolve_path,
)
from audio_data.project_config import (
    get_config_section,
    get_config_value,
    load_project_config,
    merge_config_sections,
    resolve_configured_path_value,
)

logger = logging.getLogger(__name__)
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)


DOWNLOAD_CONFIG_HELP = """config.json 建议拆为 rate_control + download 两段：
rate_control 段共享字段：
    limit_rate              yt-dlp 下载限速值
    sleep_interval          yt-dlp 下载前等待秒数
    max_sleep_interval      yt-dlp 最大随机等待秒数

download 段专属字段：
    urls                    URL 列表文件路径
    output                  下载目录
    mode                    separate / audio / video
    cookies                 cookies 文件路径或 header
    yt_dlp_cmd              yt-dlp 可执行文件名或路径
    use_add_header          是否使用 --add-header 发送 cookies
    extra_args              额外 yt-dlp 参数列表
    require_cookies_video   视频是否强制要求 cookies
    require_cookies_audio   音频是否强制要求 cookies
    record_dir              下载记录目录
"""


DEFAULT_DOWNLOADED_BOTH = "downloaded.txt"
DEFAULT_DOWNLOADED_VIDEO = "downloaded_video.txt"
DEFAULT_DOWNLOADED_AUDIO = "downloaded_audio.txt"
DEFAULT_FAILED_ALL = "failed.txt"
DEFAULT_FAILED_VIDEO = "failed_video.txt"
DEFAULT_FAILED_AUDIO = "failed_audio.txt"


def read_set(path: str) -> set:
    if not path or not os.path.exists(path):
        return set()
    with open(path, "r", encoding="utf-8") as f:
        return set(line.strip() for line in f if line.strip())


def append_line(path: str, line: str) -> None:
    dirname = os.path.dirname(path)
    if dirname and not os.path.exists(dirname):
        os.makedirs(dirname, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def run_yt_dlp(cmd: List[str]) -> bool:
    logger.info("运行命令: %s", " ".join(cmd))
    try:
        subprocess.run(cmd, check=True)
        return True
    except subprocess.CalledProcessError as e:
        logger.warning("命令失败（returncode=%s）: %s", e.returncode, " ".join(cmd))
        return False
    except FileNotFoundError:
        logger.error("未找到可执行文件: %s", cmd[0])
        sys.exit(2)


def _has_cli_option(args: List[str], option: str) -> bool:
    return any(arg == option or arg.startswith(f"{option}=") for arg in args)


def build_rate_control_args(
    extra_args: Optional[List[str]] = None,
    *,
    limit_rate: Optional[str] = None,
    sleep_interval: Optional[float] = None,
    max_sleep_interval: Optional[float] = None,
) -> List[str]:
    args = list(extra_args or [])

    if limit_rate and not _has_cli_option(args, "--limit-rate"):
        args.extend(["--limit-rate", str(limit_rate)])
    if sleep_interval is not None and not _has_cli_option(args, "--sleep-interval"):
        args.extend(["--sleep-interval", str(sleep_interval)])
    if max_sleep_interval is not None and not _has_cli_option(
        args, "--max-sleep-interval"
    ):
        args.extend(["--max-sleep-interval", str(max_sleep_interval)])

    return args


def looks_like_netscape(content: str) -> bool:
    if not content:
        return False
    if content.lstrip().startswith("# Netscape"):
        return True
    for line in content.splitlines():
        if "\t" in line:
            parts = line.split("\t")
            if len(parts) >= 7:
                return True
    return False


def looks_like_cookie_header(content: str) -> bool:
    s = content.strip()
    return bool(s) and ("=" in s) and (";" in s or s.count("=") >= 2)


def cookie_header_to_netscape(
    cookie_header: str,
    domains: Optional[List[str]] = None,
    out_path: Optional[str] = None,
) -> str:
    if domains is None:
        domains = [".bilibili.com"]
    if out_path is None:
        fd, out_path = tempfile.mkstemp(prefix="cookies_netscape_", suffix=".txt")
        os.close(fd)
    s = cookie_header.strip()
    if s.lower().startswith("cookie:"):
        s = s.split(":", 1)[1].strip()
    s = " ".join(line.strip() for line in s.splitlines() if line.strip())
    pairs: List[Tuple[str, str]] = []
    for part in s.split(";"):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        pairs.append((k.strip(), v.strip()))
    if not pairs:
        raise ValueError("无法从 cookie header 中解析到键值对。")
    expire_ts = str(int(time.time()) + 10 * 365 * 24 * 3600)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("# Netscape HTTP Cookie File\n")
        for domain in domains:
            for k, v in pairs:
                line = "\t".join([domain, "TRUE", "/", "FALSE", expire_ts, k, v])
                f.write(line + "\n")
    return out_path


def prepare_cookies_for_yt_dlp(
    cookies_path_or_content: Optional[str], use_add_header_fallback: bool = False
) -> Tuple[Optional[str], Optional[str], bool]:
    """返回 (netscape_path_or_None, cookie_header_or_None, tmp_flag)"""
    if not cookies_path_or_content:
        return (None, None, False)

    if os.path.exists(cookies_path_or_content):
        with open(cookies_path_or_content, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        if not content.strip():
            return (None, None, False)
        if looks_like_netscape(content):
            return (cookies_path_or_content, None, False)
        if looks_like_cookie_header(content):
            if use_add_header_fallback:
                one_line = " ".join(
                    line.strip() for line in content.splitlines() if line.strip()
                )
                return (None, one_line, False)
            else:
                tmp = cookie_header_to_netscape(content)
                return (tmp, None, True)
        return (None, None, False)
    else:
        content = cookies_path_or_content.strip()
        if looks_like_cookie_header(content):
            if use_add_header_fallback:
                one_line = " ".join(
                    line.strip() for line in content.splitlines() if line.strip()
                )
                return (None, one_line, False)
            else:
                tmp = cookie_header_to_netscape(content)
                return (tmp, None, True)
        return (None, None, False)


def download_urls(
    url_list_file: str = DEFAULT_URL_LIST_FILE,
    output_dir: str = DEFAULT_DOWNLOADS_DIR,
    mode: str = "separate",
    cookies_file: str = DEFAULT_COOKIES_FILE,
    use_add_header_fallback: bool = False,
    common_extra_args: Optional[List[str]] = None,
    yt_dlp_cmd: str = "yt-dlp",
    record_dir: Optional[str] = None,
    require_cookies_for_video: bool = True,
    require_cookies_for_audio: bool = True,
):
    common_extra_args = common_extra_args or []
    url_list_file = os.fspath(resolve_path(url_list_file, DEFAULT_URL_LIST_FILE))
    output_dir = os.fspath(resolve_path(output_dir, DEFAULT_DOWNLOADS_DIR))
    record_dir = os.fspath(resolve_path(record_dir, DEFAULT_STATE_DIR))
    cookies_source = DEFAULT_COOKIES_FILE if cookies_file is None else cookies_file
    cookies_source_label = "<empty>" if cookies_source == "" else "<cookie-header>"
    if cookies_source and not looks_like_cookie_header(cookies_source):
        cookies_source = os.fspath(resolve_path(cookies_source, DEFAULT_COOKIES_FILE))
        cookies_source_label = cookies_source

    # 默认将记录文件放在仓库下的 `state/` 目录，避免污染根目录
    os.makedirs(record_dir, exist_ok=True)

    downloaded_both = os.path.join(record_dir, DEFAULT_DOWNLOADED_BOTH)
    downloaded_video = os.path.join(record_dir, DEFAULT_DOWNLOADED_VIDEO)
    downloaded_audio = os.path.join(record_dir, DEFAULT_DOWNLOADED_AUDIO)
    failed_all = os.path.join(record_dir, DEFAULT_FAILED_ALL)
    failed_video = os.path.join(record_dir, DEFAULT_FAILED_VIDEO)
    failed_audio = os.path.join(record_dir, DEFAULT_FAILED_AUDIO)

    os.makedirs(output_dir, exist_ok=True)

    all_urls = read_set(url_list_file)
    done_both = read_set(downloaded_both)
    done_video = read_set(downloaded_video)
    done_audio = read_set(downloaded_audio)

    netscape_cookies, cookie_header, tmp_flag = prepare_cookies_for_yt_dlp(
        cookies_source, use_add_header_fallback
    )
    cookies_available = bool(netscape_cookies or cookie_header)
    if cookie_header:
        logger.info(
            "检测到 Cookie header，将使用 --add-header 发送 Cookie（若不想，请把 use_add_header_fallback=True）。"
        )
    elif netscape_cookies:
        logger.info("使用 Netscape cookies 文件: %s", netscape_cookies)
    else:
        if require_cookies_for_video or require_cookies_for_audio:
            logger.error(
                "未检测到有效的 cookies（尝试路径: %s），但已配置为必须使用 cookies 才能下载媒体。请通过 --cookies 指定文件或把 Cookie 内容放到该文件，或使用 --use-add-header。",
                cookies_source_label,
            )
        else:
            logger.info("未使用 cookies 或 cookies 无效。")

    to_process = [u for u in sorted(all_urls) if u not in done_both]
    logger.info(
        "共有 %s 个链接，待处理 %s 个（已在 %s 标记的将被跳过）。",
        len(all_urls),
        len(to_process),
        downloaded_both,
    )
    if not to_process:
        return {"processed": 0, "skipped": 0}

    processed = 0
    succeeded = 0

    for url in to_process:
        processed += 1
        logger.info("--- 处理: %s", url)

        # VIDEO
        if mode in ("separate", "video"):
            if url in done_video:
                logger.info("已下载 video 部分，跳过 video: %s", url)
                video_ok = True
            else:
                if require_cookies_for_video and not cookies_available:
                    logger.error(
                        "跳过 video 下载（需要 cookies，但未检测到有效 cookies）: %s",
                        url,
                    )
                    append_line(failed_video, url)
                    video_ok = False
                else:
                    cmd = [yt_dlp_cmd, "-f", "bestvideo", "-P", output_dir, url]
                    if netscape_cookies:
                        cmd.extend(["--cookies", netscape_cookies])
                    elif cookie_header:
                        cmd.extend(["--add-header", f"Cookie: {cookie_header}"])
                    if common_extra_args:
                        cmd.extend(common_extra_args)
                    video_ok = run_yt_dlp(cmd)
                    if video_ok:
                        append_line(downloaded_video, url)
                    else:
                        append_line(failed_video, url)
        else:
            video_ok = True

        # AUDIO
        if mode in ("separate", "audio"):
            if url in done_audio:
                logger.info("已下载 audio 部分，跳过 audio: %s", url)
                audio_ok = True
            else:
                if require_cookies_for_audio and not cookies_available:
                    logger.error(
                        "跳过 audio 下载（需要 cookies，但未检测到有效 cookies）: %s",
                        url,
                    )
                    append_line(failed_audio, url)
                    audio_ok = False
                else:
                    cmd = [yt_dlp_cmd, "-f", "bestaudio", "-P", output_dir, url]
                    if netscape_cookies:
                        cmd.extend(["--cookies", netscape_cookies])
                    elif cookie_header:
                        cmd.extend(["--add-header", f"Cookie: {cookie_header}"])
                    if common_extra_args:
                        cmd.extend(common_extra_args)
                    audio_ok = run_yt_dlp(cmd)
                    if audio_ok:
                        append_line(downloaded_audio, url)
                    else:
                        append_line(failed_audio, url)
        else:
            audio_ok = True

        if video_ok and audio_ok:
            append_line(downloaded_both, url)
            logger.info("标记已完成（both）: %s", url)
            succeeded += 1
        else:
            append_line(failed_all, url)
            logger.info("标记失败（failed_all）: %s", url)

    # 清理临时 cookies 文件（若创建）
    if tmp_flag and netscape_cookies and os.path.exists(netscape_cookies):
        try:
            os.remove(netscape_cookies)
            logger.info("已删除临时 cookies 文件: %s", netscape_cookies)
        except Exception as e:
            logger.warning("删除临时 cookies 文件时出错: %s", e)

    logger.info("全部处理完成。成功 %s / %s", succeeded, processed)
    return {"processed": processed, "succeeded": succeeded}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="批量下载 B 站 URL 列表（支持断点重跑、分离音视频）。支持从 config.json 的 download 段读取默认参数。",
        epilog=DOWNLOAD_CONFIG_HELP,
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
        help="只打印 download 段支持的配置键，不执行命令。",
    )
    parser.add_argument(
        "--urls",
        "-u",
        help=f"每行一个 URL 的文件（默认 {DEFAULT_URL_LIST_FILE}）",
    )
    parser.add_argument(
        "--cookies",
        "-c",
        help="Netscape cookies 文件或 Cookie header 字符串",
    )
    parser.add_argument(
        "--output",
        "-o",
        help=f"下载目录（默认 {DEFAULT_DOWNLOADS_DIR}）",
    )
    parser.add_argument("--mode", "-m", choices=["separate", "audio", "video"])
    parser.add_argument("--yt-dlp-cmd", help="yt-dlp 可执行文件名或路径")
    parser.add_argument("--limit-rate", help="yt-dlp 下载限速值，例如 1M")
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
    add_header_group = parser.add_mutually_exclusive_group()
    add_header_group.add_argument(
        "--use-add-header",
        dest="use_add_header",
        action="store_true",
        default=argparse.SUPPRESS,
        help="若为 Cookie header，则使用 --add-header 而非生成临时 cookies 文件",
    )
    add_header_group.add_argument(
        "--no-use-add-header",
        dest="use_add_header",
        action="store_false",
        default=argparse.SUPPRESS,
        help="禁用 --add-header。",
    )
    parser.add_argument(
        "--extra-args",
        nargs="*",
        default=argparse.SUPPRESS,
        help="额外传递给 yt-dlp 的参数（列表形式）",
    )
    require_video_group = parser.add_mutually_exclusive_group()
    require_video_group.add_argument(
        "--require-cookies-video",
        dest="require_cookies_video",
        action="store_true",
        default=argparse.SUPPRESS,
        help="强制视频下载必须使用 cookies（若未检测到有效 cookies，video 下载将被跳过并标记失败）",
    )
    require_video_group.add_argument(
        "--no-require-cookies-video",
        dest="require_cookies_video",
        action="store_false",
        default=argparse.SUPPRESS,
        help="允许在无 cookies 时下载视频（不推荐）",
    )
    require_audio_group = parser.add_mutually_exclusive_group()
    require_audio_group.add_argument(
        "--require-cookies-audio",
        dest="require_cookies_audio",
        action="store_true",
        default=argparse.SUPPRESS,
        help="强制音频下载必须使用 cookies（若未检测到有效 cookies，audio 下载将被跳过并标记失败）",
    )
    require_audio_group.add_argument(
        "--no-require-cookies-audio",
        dest="require_cookies_audio",
        action="store_false",
        default=argparse.SUPPRESS,
        help="允许在无 cookies 时下载音频（不推荐）",
    )
    parser.add_argument(
        "--record-dir",
        help=f"下载记录目录（默认 {DEFAULT_STATE_DIR}）",
    )

    parsed_args = vars(parser.parse_args(argv))
    if parsed_args.pop("show_config_keys"):
        print(DOWNLOAD_CONFIG_HELP)
        return 0

    config = load_project_config(parsed_args.pop("config"), logger=logger)
    shared_rate_control_config = get_config_section(config, "rate_control")
    command_config = merge_config_sections(
        shared_rate_control_config,
        get_config_section(config, "download"),
    )

    url_list_file = resolve_configured_path_value(
        parsed_args,
        command_config,
        "urls",
        DEFAULT_URL_LIST_FILE,
    )
    output_dir = resolve_configured_path_value(
        parsed_args,
        command_config,
        "output",
        DEFAULT_DOWNLOADS_DIR,
    )
    cookies_file = get_config_value(
        parsed_args, command_config, "cookies", DEFAULT_COOKIES_FILE
    )
    if cookies_file and not looks_like_cookie_header(str(cookies_file)):
        cookies_file = str(resolve_path(str(cookies_file), DEFAULT_COOKIES_FILE))
    mode = get_config_value(parsed_args, command_config, "mode", "separate")
    yt_dlp_cmd = get_config_value(parsed_args, command_config, "yt_dlp_cmd", "yt-dlp")
    limit_rate = get_config_value(parsed_args, command_config, "limit_rate", None)
    sleep_interval = get_config_value(
        parsed_args,
        command_config,
        "sleep_interval",
        None,
    )
    max_sleep_interval = get_config_value(
        parsed_args,
        command_config,
        "max_sleep_interval",
        None,
    )
    use_add_header = get_config_value(
        parsed_args, command_config, "use_add_header", False
    )
    extra_args = get_config_value(parsed_args, command_config, "extra_args", [])
    extra_args = build_rate_control_args(
        list(extra_args or []),
        limit_rate=limit_rate,
        sleep_interval=sleep_interval,
        max_sleep_interval=max_sleep_interval,
    )
    require_cookies_video = get_config_value(
        parsed_args,
        command_config,
        "require_cookies_video",
        True,
    )
    require_cookies_audio = get_config_value(
        parsed_args,
        command_config,
        "require_cookies_audio",
        True,
    )
    record_dir = resolve_configured_path_value(
        parsed_args,
        command_config,
        "record_dir",
        DEFAULT_STATE_DIR,
    )

    download_urls(
        url_list_file=url_list_file,
        output_dir=output_dir,
        mode=mode,
        cookies_file=cookies_file,
        use_add_header_fallback=bool(use_add_header),
        common_extra_args=extra_args,
        yt_dlp_cmd=yt_dlp_cmd,
        record_dir=record_dir,
        require_cookies_for_video=bool(require_cookies_video),
        require_cookies_for_audio=bool(require_cookies_audio),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
