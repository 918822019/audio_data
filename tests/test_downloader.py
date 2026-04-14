from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from audio_data import downloader


class DownloaderTestCase(unittest.TestCase):
    @mock.patch("audio_data.downloader.download_urls")
    def test_downloader_main_reads_rate_control_from_config(
        self,
        mocked_download: mock.Mock,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.json"
            urls_path = Path(temp_dir) / "urls.txt"
            urls_path.write_text("https://example.com/video\n", encoding="utf-8")
            config_path.write_text(
                json.dumps(
                    {
                        "rate_control": {
                            "limit_rate": "700K",
                            "sleep_interval": 5.0,
                            "max_sleep_interval": 8.0,
                        },
                        "download": {
                            "urls": str(urls_path),
                        },
                    }
                ),
                encoding="utf-8",
            )

            exit_code = downloader.main(["--config", str(config_path)])

        self.assertEqual(exit_code, 0)
        mocked_download.assert_called_once()
        self.assertEqual(
            mocked_download.call_args.kwargs["common_extra_args"],
            [
                "--limit-rate",
                "700K",
                "--sleep-interval",
                "5.0",
                "--max-sleep-interval",
                "8.0",
            ],
        )
