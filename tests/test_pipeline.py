from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from audio_data import pipeline


class PipelineTestCase(unittest.TestCase):
    @mock.patch("audio_data.pipeline.load_project_config", return_value={})
    @mock.patch("audio_data.pipeline.pipeline_search_extract_download_for_label_groups")
    def test_pipeline_main_runs_each_keyword_as_label_group(
        self,
        mocked_pipeline: mock.Mock,
        mocked_config: mock.Mock,
    ) -> None:
        del mocked_config
        mocked_pipeline.return_value = {
            "labels": [],
            "results": [],
            "summary": {"total_labels": 2, "total_keywords": 2},
        }

        exit_code = pipeline.main(
            [
                "--keyword",
                "少御",
                "--keyword",
                "温柔",
                "--no-download",
            ]
        )

        self.assertEqual(exit_code, 0)
        mocked_pipeline.assert_called_once()
        self.assertEqual(
            mocked_pipeline.call_args.kwargs["label_groups"],
            [
                {"label": "少御", "label_key": "少御", "keywords": ["少御"]},
                {"label": "温柔", "label_key": "温柔", "keywords": ["温柔"]},
            ],
        )

    @mock.patch("audio_data.pipeline.pipeline_search_extract_download_for_label_groups")
    def test_pipeline_main_reads_shared_query_and_rate_control_from_config(
        self,
        mocked_pipeline: mock.Mock,
    ) -> None:
        mocked_pipeline.return_value = {
            "labels": [],
            "results": [],
            "summary": {"total_labels": 1, "total_keywords": 2},
        }

        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.json"
            config_path.write_text(
                json.dumps(
                    {
                        "query": {
                            "labels": [
                                {
                                    "label": "御姐系",
                                    "keywords": ["御姐", "高冷御姐"],
                                }
                            ],
                            "search_delay_min_seconds": 1.0,
                            "search_delay_max_seconds": 2.5,
                            "extract_delay_seconds": 0.8,
                        },
                        "rate_control": {
                            "limit_rate": "600K",
                            "sleep_interval": 4.0,
                            "max_sleep_interval": 9.0,
                        },
                        "pipeline": {
                            "download": False,
                        },
                    }
                ),
                encoding="utf-8",
            )

            exit_code = pipeline.main(["--config", str(config_path), "--no-download"])

        self.assertEqual(exit_code, 0)
        mocked_pipeline.assert_called_once()
        self.assertEqual(
            mocked_pipeline.call_args.kwargs["label_groups"],
            [
                {
                    "label": "御姐系",
                    "label_key": "御姐系",
                    "keywords": ["御姐", "高冷御姐"],
                }
            ],
        )
        self.assertEqual(
            mocked_pipeline.call_args.kwargs["search_delay_min_seconds"],
            1.0,
        )
        self.assertEqual(
            mocked_pipeline.call_args.kwargs["search_delay_max_seconds"],
            2.5,
        )
        self.assertEqual(
            mocked_pipeline.call_args.kwargs["extract_delay_seconds"],
            0.8,
        )
        self.assertEqual(mocked_pipeline.call_args.kwargs["limit_rate"], "600K")
        self.assertEqual(mocked_pipeline.call_args.kwargs["sleep_interval"], 4.0)
        self.assertEqual(
            mocked_pipeline.call_args.kwargs["max_sleep_interval"],
            9.0,
        )

    @mock.patch("audio_data.pipeline.pipeline_search_extract_download")
    def test_pipeline_label_groups_split_output_and_record_dirs(
        self,
        mocked_pipeline: mock.Mock,
    ) -> None:
        mocked_pipeline.return_value = {
            "label": "御姐系",
            "label_key": "御姐系",
            "keyword": "御姐",
            "output_dir": "downloads/御姐系",
            "record_dir": "state/御姐系",
            "page_urls": [],
            "extracted": [],
            "download_result": {"processed": 0, "succeeded": 0},
        }

        result = pipeline.pipeline_search_extract_download_for_label_groups(
            [
                {
                    "label": "御姐系",
                    "label_key": "御姐系",
                    "keywords": ["御姐", "高冷御姐"],
                }
            ],
            output_dir="downloads",
            downloader_kwargs={"record_dir": "state"},
            download=False,
        )

        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["label"], "御姐系")
        self.assertEqual(
            result["results"][0]["output_dir"].endswith("downloads/御姐系"), True
        )
        self.assertEqual(
            result["results"][0]["record_dir"].endswith("state/御姐系"), True
        )
        self.assertEqual(mocked_pipeline.call_count, 2)
        self.assertTrue(
            mocked_pipeline.call_args_list[0]
            .kwargs["output_dir"]
            .endswith("downloads/御姐系")
        )
        self.assertTrue(
            mocked_pipeline.call_args_list[0]
            .kwargs["downloader_kwargs"]["record_dir"]
            .endswith("state/御姐系")
        )


if __name__ == "__main__":
    unittest.main()
