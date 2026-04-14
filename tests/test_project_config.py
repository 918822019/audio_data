from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from audio_data.paths import PROJECT_ROOT
from audio_data.project_config import (
    get_config_label_groups,
    get_config_list_value,
    get_config_section,
    get_config_value,
    load_project_config,
    merge_config_sections,
    normalize_label_groups,
    normalize_label_key,
    normalize_string_list,
    resolve_configured_path,
)


class ProjectConfigTestCase(unittest.TestCase):
    def test_load_project_config_returns_empty_for_missing_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            missing = Path(temp_dir) / "missing.json"
            self.assertEqual(load_project_config(str(missing)), {})

    def test_resolve_configured_path_uses_project_root(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.json"
            config_path.write_text(
                json.dumps({"state_path": "config/custom-state.json"}),
                encoding="utf-8",
            )
            config = load_project_config(str(config_path))

        resolved = resolve_configured_path(
            config,
            "state_path",
            "config/state.json",
        )
        self.assertEqual(
            resolved,
            str(PROJECT_ROOT / "config" / "custom-state.json"),
        )

    def test_get_config_section_reads_nested_section(self) -> None:
        config = {
            "pipeline": {"keyword": "少御", "pages": 3},
            "download": {"urls": "state/bilibili_urls.txt"},
        }

        self.assertEqual(
            get_config_section(config, "pipeline"),
            {"keyword": "少御", "pages": 3},
        )

    def test_get_config_section_can_fallback_to_root(self) -> None:
        config = {"state_path": "config/state.json"}

        self.assertEqual(
            get_config_section(config, "click", fallback_to_root=True),
            config,
        )

    def test_get_config_value_prefers_cli_over_config(self) -> None:
        cli_args = {"keyword": "温柔"}
        config = {"keyword": "少御"}

        self.assertEqual(get_config_value(cli_args, config, "keyword", None), "温柔")

    def test_get_config_value_falls_back_to_config_when_cli_is_none(self) -> None:
        cli_args = {"keyword": None}
        config = {"keyword": "少御"}

        self.assertEqual(get_config_value(cli_args, config, "keyword", None), "少御")

    def test_normalize_string_list_filters_empty_items(self) -> None:
        self.assertEqual(
            normalize_string_list([" 少御 ", "", None, "温柔"]),
            ["少御", "温柔"],
        )

    def test_get_config_list_value_reads_plural_config_key(self) -> None:
        cli_args = {}
        config = {"keywords": ["少御", "温柔"]}

        self.assertEqual(
            get_config_list_value(cli_args, config, "keyword", ("keywords", "keyword")),
            ["少御", "温柔"],
        )

    def test_merge_config_sections_prefers_later_values(self) -> None:
        merged = merge_config_sections(
            {"pages": 3, "download": False},
            {"download": True, "output": "downloads"},
        )

        self.assertEqual(
            merged,
            {"pages": 3, "download": True, "output": "downloads"},
        )

    def test_normalize_label_groups_supports_keyword_lists(self) -> None:
        self.assertEqual(
            normalize_label_groups(
                [
                    {
                        "label": "御姐系",
                        "keywords": ["御姐", "高冷御姐", "御姐"],
                    }
                ]
            ),
            [
                {
                    "label": "御姐系",
                    "label_key": "御姐系",
                    "keywords": ["御姐", "高冷御姐"],
                }
            ],
        )

    def test_get_config_label_groups_reads_labels_section(self) -> None:
        cli_args = {}
        config = {
            "labels": [
                {"label": "御姐系", "keywords": ["御姐", "高冷御姐"]},
                {"label": "温柔系", "keywords": ["温柔"]},
            ]
        }

        self.assertEqual(
            get_config_label_groups(cli_args, config),
            [
                {
                    "label": "御姐系",
                    "label_key": "御姐系",
                    "keywords": ["御姐", "高冷御姐"],
                },
                {
                    "label": "温柔系",
                    "label_key": "温柔系",
                    "keywords": ["温柔"],
                },
            ],
        )

    def test_normalize_label_key_replaces_path_separators(self) -> None:
        self.assertEqual(normalize_label_key("强势/御姐"), "强势_御姐")


if __name__ == "__main__":
    unittest.main()
