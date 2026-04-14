from __future__ import annotations

from pathlib import Path
from typing import Union

PathLike = Union[str, Path]

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parent

DEFAULT_CONFIG_FILE = "config.json"
DEFAULT_CONFIG_DIR = "config"
DEFAULT_STATE_DIR = "state"
DEFAULT_DOWNLOADS_DIR = "downloads"
DEFAULT_STORAGE_STATE_FILE = "config/state.json"
DEFAULT_COOKIES_FILE = "config/cookies.txt"
DEFAULT_URL_LIST_FILE = "state/bilibili_urls.txt"


def resolve_path(path: PathLike | None, default: str | None = None) -> Path:
    raw_value = default if path in (None, "") else path
    if raw_value is None:
        raise ValueError("path and default cannot both be empty")

    candidate = Path(raw_value).expanduser()
    if not candidate.is_absolute():
        candidate = PROJECT_ROOT / candidate
    return candidate


def ensure_directory(path: PathLike | None, default: str | None = None) -> Path:
    directory = resolve_path(path, default)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def ensure_parent(path: PathLike | None, default: str | None = None) -> Path:
    file_path = resolve_path(path, default)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    return file_path
