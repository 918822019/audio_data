from __future__ import annotations

import json
import logging
import re
from typing import Any, Mapping

from audio_data.paths import DEFAULT_CONFIG_FILE, resolve_path


def load_project_config(
    config_path: str | None = None, logger: logging.Logger | None = None
) -> dict[str, Any]:
    path = resolve_path(config_path, DEFAULT_CONFIG_FILE)
    if not path.exists():
        return {}

    try:
        with path.open("r", encoding="utf-8") as config_file:
            data = json.load(config_file)
    except Exception as exc:
        if logger is not None:
            logger.warning("读取配置文件失败: %s", exc)
        return {}

    return data if isinstance(data, dict) else {}


def get_config_section(
    config: Mapping[str, Any],
    section_name: str,
    *,
    fallback_to_root: bool = False,
) -> dict[str, Any]:
    candidates = [
        section_name,
        section_name.replace("-", "_"),
        section_name.replace("_", "-"),
    ]
    for candidate in candidates:
        value = config.get(candidate)
        if isinstance(value, dict):
            return value

    if fallback_to_root and isinstance(config, dict):
        return dict(config)
    return {}


def merge_config_sections(*sections: Mapping[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for section in sections:
        if isinstance(section, Mapping):
            merged.update(section)
    return merged


def get_config_value(
    cli_args: Mapping[str, Any],
    config: Mapping[str, Any],
    key: str,
    default: Any,
) -> Any:
    if key in cli_args:
        value = cli_args[key]
        if value is not None:
            return value
    return config.get(key, default)


def normalize_string_list(value: Any) -> list[str]:
    if value is None:
        return []

    if isinstance(value, str):
        raw_values = [value]
    elif isinstance(value, (list, tuple, set)):
        raw_values = list(value)
    else:
        raw_values = [value]

    normalized: list[str] = []
    for item in raw_values:
        if item is None:
            continue
        text = str(item).strip()
        if text:
            normalized.append(text)
    return normalized


def normalize_label_key(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return "default"
    text = re.sub(r"[\\/:*?\"<>|]+", "_", text)
    text = re.sub(r"\s+", "_", text)
    text = text.strip("._")
    return text or "default"


def normalize_label_groups(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []

    if isinstance(value, (list, tuple, set)):
        raw_groups = list(value)
    else:
        raw_groups = [value]

    normalized_groups: list[dict[str, Any]] = []
    for raw_group in raw_groups:
        if isinstance(raw_group, Mapping):
            label = str(
                raw_group.get("label")
                or raw_group.get("name")
                or raw_group.get("keyword")
                or ""
            ).strip()
            keywords = normalize_string_list(raw_group.get("keywords"))
            if not keywords:
                keywords = normalize_string_list(
                    raw_group.get("keyword")
                    or raw_group.get("query")
                    or raw_group.get("term")
                )
        else:
            keywords = normalize_string_list(raw_group)
            label = keywords[0] if keywords else ""

        if not keywords:
            continue
        if not label:
            label = keywords[0]

        deduped_keywords: list[str] = []
        seen_keywords: set[str] = set()
        for keyword in keywords:
            if keyword in seen_keywords:
                continue
            seen_keywords.add(keyword)
            deduped_keywords.append(keyword)

        normalized_groups.append(
            {
                "label": label,
                "label_key": normalize_label_key(label),
                "keywords": deduped_keywords,
            }
        )

    return normalized_groups


def get_config_label_groups(
    cli_args: Mapping[str, Any],
    config: Mapping[str, Any],
    *,
    cli_key: str = "keyword",
) -> list[dict[str, Any]]:
    if cli_key in cli_args and cli_args[cli_key] is not None:
        return normalize_label_groups(cli_args[cli_key])

    for config_key in ("labels", "queries", "targets"):
        label_groups = normalize_label_groups(config.get(config_key))
        if label_groups:
            return label_groups

    keyword_values = []
    for config_key in ("keywords", "keyword"):
        keyword_values = normalize_string_list(config.get(config_key))
        if keyword_values:
            break

    return normalize_label_groups(keyword_values)


def get_config_list_value(
    cli_args: Mapping[str, Any],
    config: Mapping[str, Any],
    cli_key: str,
    config_keys: tuple[str, ...],
    default: list[str] | None = None,
) -> list[str]:
    if cli_key in cli_args and cli_args[cli_key] is not None:
        return normalize_string_list(cli_args[cli_key])

    for config_key in config_keys:
        values = normalize_string_list(config.get(config_key))
        if values:
            return values

    return list(default or [])


def resolve_configured_path_value(
    cli_args: Mapping[str, Any],
    config: Mapping[str, Any],
    key: str,
    default: str,
) -> str:
    return str(resolve_path(get_config_value(cli_args, config, key, default), default))


def resolve_configured_path(config: Mapping[str, Any], key: str, default: str) -> str:
    return str(resolve_path(config.get(key), default))
