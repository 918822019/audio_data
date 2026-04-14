from __future__ import annotations

"""
上传本地文件或目录到 ModelScope 仓库（model 或 dataset）。

用法示例：
1) 通过命令行上传目录（使用环境变量提供 token）：
    MODELSCOPE_API_TOKEN=xxx python -m audio_data upload-modelscope --repo-id owner/dataset --local-path /path/to/dir

2) 上传单个文件并指定目标路径：
    MODELSCOPE_API_TOKEN=xxx python -m audio_data upload-modelscope --repo-id owner/dataset --local-path /path/to/file.mp4 --path-in-repo path/in/repo/file.mp4

3) 使用 config.json 中的 modelscope_upload 段：
    在 `config.json` 添加 `modelscope_upload` 段，然后运行：
    python -m audio_data upload-modelscope

要点说明：
- 当 `local_path` 为目录时，脚本会调用 `HubApi.upload_folder(...)`，支持 `include`/`exclude` glob 过滤。
- 当 `local_path` 为文件时，脚本会调用 `HubApi.upload_file(...)`。
- `token` 可通过 `--token` 选项或环境变量 `MODELSCOPE_API_TOKEN` 提供。
- `repo_type` 默认为 `dataset`；若上传模型请传 `--repo-type model`。
"""

import argparse
import os
from pathlib import Path
from typing import Any

from audio_data.paths import DEFAULT_CONFIG_FILE, resolve_path
from audio_data.project_config import (
    get_config_section,
    get_config_value,
    load_project_config,
    merge_config_sections,
    normalize_string_list,
)


MODELSCOPE_UPLOAD_CONFIG_HELP = """config.json 的 modelscope_upload 段支持字段：
    repo_id             目标仓库，格式 owner_name/repo_name
    local_path          本地文件或目录路径
    path_in_repo        上传到仓库中的目标路径（可选）
    repo_type           仓库类型，model 或 dataset（默认 dataset）
    token               ModelScope Access Token（可选）
    endpoint            自定义 ModelScope endpoint（可选）
    commit_message      提交信息
    commit_description  提交描述（可选）
    revision            分支名（可选）
    include             上传白名单模式，支持多个 glob（仅目录上传时生效）
    exclude             上传黑名单模式，支持多个 glob（仅目录上传时生效）
    max_workers         目录上传并发数

说明：
    1) local_path 是目录时，会调用 api.upload_folder(...)
    2) local_path 是文件时，会调用 api.upload_file(...)
"""


def _to_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _resolve_local_path(local_path: str) -> Path:
    return resolve_path(local_path, local_path)


def run_upload(config_args: dict[str, Any]) -> int:
    """
    执行上传操作。

    参数:
      config_args: 合并后的参数字典，常见键:
        - repo_id: str, 目标仓库 owner/repo
        - local_path: str, 本地文件或目录路径
        - path_in_repo: str|None, 上传到仓库的目标路径
        - repo_type: 'model'|'dataset'
        - token: str|None, ModelScope token，若为空则使用环境变量 MODELSCOPE_API_TOKEN
        - include/exclude: list[str], 仅目录上传时生效的 glob 列表
        - max_workers: int, 目录上传并发数
    返回值:
      0 成功退出，否则通过 SystemExit 抛出错误并退出。
    """
    try:
        from modelscope.hub.api import HubApi  # type: ignore[import-untyped]
    except ImportError:
        raise SystemExit("未安装 modelscope，请先执行: pip install modelscope")

    repo_id = _to_optional_str(config_args.get("repo_id"))
    local_path_raw = _to_optional_str(config_args.get("local_path"))
    path_in_repo = _to_optional_str(config_args.get("path_in_repo"))
    repo_type = (_to_optional_str(config_args.get("repo_type")) or "dataset").lower()
    token = _to_optional_str(config_args.get("token")) or os.getenv(
        "MODELSCOPE_API_TOKEN"
    )
    endpoint = _to_optional_str(config_args.get("endpoint"))
    commit_message = (
        _to_optional_str(config_args.get("commit_message"))
        or "upload folder/file to modelscope"
    )
    commit_description = _to_optional_str(config_args.get("commit_description"))
    revision = _to_optional_str(config_args.get("revision")) or "master"
    include = normalize_string_list(config_args.get("include"))
    exclude = normalize_string_list(config_args.get("exclude"))
    max_workers = config_args.get("max_workers", 8)

    if not repo_id:
        raise SystemExit(
            "缺少 repo_id，请通过 --repo-id 或 config.json 的 "
            "modelscope_upload.repo_id 提供"
        )
    if not local_path_raw:
        raise SystemExit(
            "缺少 local_path，请通过 --local-path 或 config.json 的 "
            "modelscope_upload.local_path 提供"
        )
    if repo_type not in {"model", "dataset"}:
        raise SystemExit("repo_type 仅支持 model 或 dataset")

    local_path = _resolve_local_path(local_path_raw)
    if not local_path.exists():
        raise SystemExit(f"本地路径不存在: {local_path}")

    api = HubApi(endpoint=endpoint) if endpoint else HubApi()

    if local_path.is_dir():
        result = api.upload_folder(
            repo_id=repo_id,
            folder_path=str(local_path),
            path_in_repo=path_in_repo or "",
            commit_message=commit_message,
            commit_description=commit_description,
            token=token,
            repo_type=repo_type,
            allow_patterns=include or None,
            ignore_patterns=exclude or None,
            max_workers=int(max_workers),
            revision=revision,
        )
        print(f"目录上传完成: {local_path} -> {repo_id}")
        if result is not None:
            print(result)
        return 0

    target_path_in_repo = path_in_repo or local_path.name
    result = api.upload_file(
        path_or_fileobj=str(local_path),
        path_in_repo=target_path_in_repo,
        repo_id=repo_id,
        token=token,
        repo_type=repo_type,
        commit_message=commit_message,
        commit_description=commit_description,
        revision=revision,
    )
    print(f"文件上传完成: {local_path} -> {repo_id}:{target_path_in_repo}")
    print(result)
    return 0


def main(argv: list[str] | None = None) -> int:
    """
    命令行入口：解析 CLI 参数，合并 `config.json` 中的 `modelscope_upload` 段，
    并将最终参数传递给 `run_upload` 执行上传。

    也支持 `--show-config-keys` 仅打印可用配置键说明。
    """
    parser = argparse.ArgumentParser(
        description=(
            "上传本地文件/目录到 ModelScope 仓库。"
            "支持 config.json 的 modelscope_upload 段。"
        ),
        epilog=MODELSCOPE_UPLOAD_CONFIG_HELP,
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
        help="只打印 modelscope_upload 段支持的配置键，不执行上传。",
    )
    parser.add_argument("--repo-id", help="目标仓库，格式 owner_name/repo_name")
    parser.add_argument("--local-path", help="本地文件或目录路径")
    parser.add_argument("--path-in-repo", help="上传到仓库中的目标路径")
    parser.add_argument(
        "--repo-type",
        choices=["model", "dataset"],
        help="仓库类型，默认 dataset",
    )
    parser.add_argument("--token", help="ModelScope Access Token")
    parser.add_argument("--endpoint", help="自定义 ModelScope endpoint")
    parser.add_argument("--commit-message", help="提交信息")
    parser.add_argument("--commit-description", help="提交描述")
    parser.add_argument("--revision", help="分支名")
    parser.add_argument(
        "--include",
        action="append",
        help="上传白名单 glob，可重复传入，仅目录上传时生效",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        help="上传黑名单 glob，可重复传入，仅目录上传时生效",
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        help="目录上传并发数，默认 8",
    )

    parsed_args = vars(parser.parse_args(argv))
    if parsed_args.pop("show_config_keys"):
        print(MODELSCOPE_UPLOAD_CONFIG_HELP)
        return 0

    config = load_project_config(parsed_args.pop("config"))
    command_config = merge_config_sections(
        get_config_section(config, "modelscope_upload"),
        get_config_section(config, "modelscope-upload"),
    )

    merged_args = {
        "repo_id": get_config_value(
            parsed_args,
            command_config,
            "repo_id",
            None,
        ),
        "local_path": get_config_value(
            parsed_args,
            command_config,
            "local_path",
            None,
        ),
        "path_in_repo": get_config_value(
            parsed_args, command_config, "path_in_repo", None
        ),
        "repo_type": get_config_value(
            parsed_args, command_config, "repo_type", "dataset"
        ),
        "token": get_config_value(parsed_args, command_config, "token", None),
        "endpoint": get_config_value(
            parsed_args,
            command_config,
            "endpoint",
            None,
        ),
        "commit_message": get_config_value(
            parsed_args,
            command_config,
            "commit_message",
            "upload folder/file to modelscope",
        ),
        "commit_description": get_config_value(
            parsed_args, command_config, "commit_description", None
        ),
        "revision": get_config_value(
            parsed_args,
            command_config,
            "revision",
            None,
        ),
        "include": get_config_value(
            parsed_args,
            command_config,
            "include",
            [],
        ),
        "exclude": get_config_value(
            parsed_args,
            command_config,
            "exclude",
            [],
        ),
        "max_workers": get_config_value(
            parsed_args,
            command_config,
            "max_workers",
            8,
        ),
    }

    return run_upload(merged_args)


if __name__ == "__main__":
    raise SystemExit(main())
