from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from audio_data import extract_snapshot


class ExtractSnapshotTestCase(unittest.TestCase):
    @mock.patch(
        "audio_data.extract_snapshot.pipeline_search_extract_download_for_label_groups"
    )
    def test_extract_main_supports_label_groups_from_shared_query_config(
        self,
        mocked_pipeline: mock.Mock,
    ) -> None:
        mocked_pipeline.return_value = {
            "labels": [
                {
                    "label": "御姐系",
                    "label_key": "御姐系",
                    "keywords": ["御姐", "高冷御姐"],
                }
            ],
            "results": [],
            "summary": {"total_labels": 1, "total_keywords": 2},
        }

        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            output_path = temp_path / "snapshot.json"
            config_path = temp_path / "config.json"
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
                            "search_delay_max_seconds": 2.0,
                            "extract_delay_seconds": 0.6,
                        },
                        "rate_control": {
                            "limit_rate": "600K",
                            "sleep_interval": 4.0,
                            "max_sleep_interval": 9.0,
                        },
                        "extract": {
                            "output": str(output_path),
                            "download": False,
                        },
                    }
                ),
                encoding="utf-8",
            )

            exit_code = extract_snapshot.main(["--config", str(config_path)])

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
                2.0,
            )
            self.assertEqual(
                mocked_pipeline.call_args.kwargs["extract_delay_seconds"],
                0.6,
            )
            self.assertEqual(mocked_pipeline.call_args.kwargs["limit_rate"], "600K")
            self.assertEqual(mocked_pipeline.call_args.kwargs["sleep_interval"], 4.0)
            self.assertEqual(
                mocked_pipeline.call_args.kwargs["max_sleep_interval"],
                9.0,
            )
            self.assertTrue(output_path.exists())
            self.assertEqual(
                json.loads(output_path.read_text(encoding="utf-8"))["labels"][0][
                    "label"
                ],
                "御姐系",
            )


if __name__ == "__main__":
    unittest.main()
