from __future__ import annotations

import argparse
import json

from audio_data.paths import DEFAULT_CONFIG_FILE, ensure_parent
from audio_data.pipeline import (
    pipeline_search_extract_download,
    pipeline_search_extract_download_for_label_groups,
)
from audio_data.project_config import (
    get_config_label_groups,
    get_config_section,
    get_config_value,
    load_project_config,
    merge_config_sections,
    resolve_configured_path_value,
)


DEFAULT_EXTRACT_OUTPUT = "state/extracted_10pages.json"

EXTRACT_CONFIG_HELP = """config.json 建议拆为 query + rate_control + extract 三段：
query 段共享字段：
    labels                     推荐一关键词一 label，也兼容 {label, keywords} 分组
    keyword / keywords         旧写法，未配置 labels 时仍可兼容
    pages                      搜索页数
    search_delay_min_seconds   每次搜索请求前的最小等待秒数
    search_delay_max_seconds   每次搜索请求前的最大等待秒数
    extract_delay_seconds      顺序提取媒体信息时的每条等待秒数
    allow_network_concurrency  是否允许并发网络请求

rate_control 段共享字段：
    limit_rate                 yt-dlp 下载限速值
    sleep_interval             yt-dlp 下载前等待秒数
    max_sleep_interval         yt-dlp 最大随机等待秒数

extract 段专属字段：
    output                     输出 JSON 路径
    download                   是否同时执行下载
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="运行提取流程，并将结果写入 JSON 快照。支持从 config.json 的 extract 段读取默认参数。",
        epilog=EXTRACT_CONFIG_HELP,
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
        help="只打印 extract 段支持的配置键，不执行命令。",
    )
    parser.add_argument(
        "--keyword",
        "-k",
        action="append",
        help="搜索关键词，可重复传入多次",
    )
    parser.add_argument("--pages", "-p", type=int, help="搜索页数")
    parser.add_argument(
        "--output",
        "-o",
        help=f"输出 JSON 路径（默认 {DEFAULT_EXTRACT_OUTPUT}）",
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
    concurrency_group = parser.add_mutually_exclusive_group()
    concurrency_group.add_argument(
        "--allow-network-concurrency",
        dest="allow_network_concurrency",
        action="store_true",
        default=argparse.SUPPRESS,
        help="允许并发网络请求",
    )
    concurrency_group.add_argument(
        "--no-allow-network-concurrency",
        dest="allow_network_concurrency",
        action="store_false",
        default=argparse.SUPPRESS,
        help="禁用并发网络请求",
    )
    download_group = parser.add_mutually_exclusive_group()
    download_group.add_argument(
        "--download",
        dest="download",
        action="store_true",
        default=argparse.SUPPRESS,
        help="同时执行下载",
    )
    download_group.add_argument(
        "--no-download",
        dest="download",
        action="store_false",
        default=argparse.SUPPRESS,
        help="仅提取媒体信息，不执行下载",
    )
    parsed_args = vars(parser.parse_args(argv))
    if parsed_args.pop("show_config_keys"):
        print(EXTRACT_CONFIG_HELP)
        return 0

    config = load_project_config(parsed_args.pop("config"))
    shared_query_config = get_config_section(config, "query")
    shared_rate_control_config = get_config_section(config, "rate_control")
    command_config = merge_config_sections(
        shared_query_config,
        shared_rate_control_config,
        get_config_section(config, "extract"),
    )

    label_groups = get_config_label_groups(parsed_args, command_config)
    if not label_groups:
        parser.error(
            "必须通过 --keyword（可重复）或 config.json 的 query.labels / query.keywords / extract.keywords 提供搜索配置。"
        )

    pages = get_config_value(parsed_args, command_config, "pages", 10)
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
        DEFAULT_EXTRACT_OUTPUT,
    )
    allow_network_concurrency = get_config_value(
        parsed_args,
        command_config,
        "allow_network_concurrency",
        False,
    )
    download = get_config_value(parsed_args, command_config, "download", False)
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

    total_keywords = sum(len(group.get("keywords") or []) for group in label_groups)
    if total_keywords == 1 and len(label_groups) == 1:
        label_group = label_groups[0]
        result = pipeline_search_extract_download(
            keyword=label_group["keywords"][0],
            pages=pages,
            search_delay_min_seconds=search_delay_min_seconds,
            search_delay_max_seconds=search_delay_max_seconds,
            extract_delay_seconds=extract_delay_seconds,
            download=bool(download),
            limit_rate=limit_rate,
            sleep_interval=sleep_interval,
            max_sleep_interval=max_sleep_interval,
            allow_network_concurrency=bool(allow_network_concurrency),
            label=label_group["label"],
            label_key=label_group["label_key"],
        )
    else:
        result = pipeline_search_extract_download_for_label_groups(
            label_groups=label_groups,
            pages=pages,
            search_delay_min_seconds=search_delay_min_seconds,
            search_delay_max_seconds=search_delay_max_seconds,
            extract_delay_seconds=extract_delay_seconds,
            download=bool(download),
            limit_rate=limit_rate,
            sleep_interval=sleep_interval,
            max_sleep_interval=max_sleep_interval,
            allow_network_concurrency=bool(allow_network_concurrency),
        )

    output_path = ensure_parent(output, DEFAULT_EXTRACT_OUTPUT)
    with output_path.open("w", encoding="utf-8") as output_file:
        json.dump(result, output_file, ensure_ascii=False, indent=2)

    print("WROTE", output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
