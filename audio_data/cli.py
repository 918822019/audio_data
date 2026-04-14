from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class CommandSpec:
    name: str
    summary: str
    config_source: str
    usage: str
    runner: Callable[[list[str]], int]


def _run_pipeline(argv: list[str]) -> int:
    from audio_data.pipeline import main

    return main(argv)


def _run_download(argv: list[str]) -> int:
    from audio_data.downloader import main

    return main(argv)


def _run_extract(argv: list[str]) -> int:
    from audio_data.extract_snapshot import main

    return main(argv)


def _run_click(argv: list[str]) -> int:
    from playwright_click import main

    return main(argv)


def _run_export_state(argv: list[str]) -> int:
    from export_storage_state import main

    return main(argv)


def _run_modelscope_upload(argv: list[str]) -> int:
    from audio_data.modelscope_upload import main

    return main(argv)


COMMANDS: dict[str, CommandSpec] = {
    "pipeline": CommandSpec(
        name="pipeline",
        summary="搜索 -> 提取 -> 下载，支持按顺序连续处理多个关键词。",
        config_source="命令行参数，或 config.json 的 pipeline 段。",
        usage='audio-data pipeline --config config.json 或 --keyword "少御" --keyword "温柔"',
        runner=_run_pipeline,
    ),
    "download": CommandSpec(
        name="download",
        summary="从 URL 列表下载音频/视频，适合已有链接文件时使用。",
        config_source="命令行参数，或 config.json 的 download 段。",
        usage="audio-data download --config config.json 或 --urls state/bilibili_urls.txt",
        runner=_run_download,
    ),
    "extract": CommandSpec(
        name="extract",
        summary="只做搜索和媒体信息提取，支持多个关键词汇总到一个 JSON 快照。",
        config_source="命令行参数，或 config.json 的 extract 段。",
        usage='audio-data extract --config config.json 或 --keyword "少御" --keyword "温柔"',
        runner=_run_extract,
    ),
    "click": CommandSpec(
        name="click",
        summary="用 Playwright 打开页面并点击目标元素。",
        config_source="主要读 config.json 的 click 段，也支持 --config 指定别的配置文件。",
        usage="audio-data click --config config.json",
        runner=_run_click,
    ),
    "export-state": CommandSpec(
        name="export-state",
        summary="打开浏览器手动登录后导出 storage state。",
        config_source="读 config.json 的 export_state 段，也支持 --output 覆盖。",
        usage="audio-data export-state --output config/state.json",
        runner=_run_export_state,
    ),
    "upload-modelscope": CommandSpec(
        name="upload-modelscope",
        summary="上传本地文件或目录到 ModelScope（支持 dataset/model 仓库）。",
        config_source="命令行参数，或 config.json 的 modelscope_upload 段。",
        usage="audio-data upload-modelscope --config config.json",
        runner=_run_modelscope_upload,
    ),
}


def _build_help_text() -> str:
    lines = [
        "audio_data 统一运行入口",
        "",
        "可用命令：",
    ]
    for command in COMMANDS.values():
        lines.extend(
            [
                f"  {command.name}",
                f"    作用: {command.summary}",
                f"    参数来源: {command.config_source}",
                f"    示例: {command.usage}",
            ]
        )

    lines.extend(
        [
            "",
            "查看帮助：",
            "  audio-data <command> --help",
            "  python -m audio_data <command> --help",
            "  audio-data help <command>",
        ]
    )
    return "\n".join(lines)


def _run_with_exit_code(command: CommandSpec, argv: list[str]) -> int:
    try:
        return command.runner(argv)
    except SystemExit as exc:
        if isinstance(exc.code, int):
            return exc.code
        return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    if not args or args[0] in {"-h", "--help"}:
        print(_build_help_text())
        return 0

    if args[0] == "help":
        if len(args) == 1:
            print(_build_help_text())
            return 0
        args = [args[1], "--help"]

    command_name, command_argv = args[0], args[1:]
    command = COMMANDS.get(command_name)
    if command is None:
        print(f"未知命令: {command_name}\n")
        print(_build_help_text())
        return 2

    return _run_with_exit_code(command, command_argv)


if __name__ == "__main__":
    raise SystemExit(main())
