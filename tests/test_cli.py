from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout

from audio_data.cli import main


class CliTestCase(unittest.TestCase):
    def test_top_level_help_lists_available_commands(self) -> None:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            exit_code = main([])

        output = buffer.getvalue()
        self.assertEqual(exit_code, 0)
        self.assertIn("pipeline", output)
        self.assertIn("download", output)
        self.assertIn("click", output)

    def test_pipeline_help_is_forwarded(self) -> None:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            exit_code = main(["help", "pipeline"])

        output = buffer.getvalue()
        self.assertEqual(exit_code, 0)
        self.assertIn("--config", output)
        self.assertIn("--keyword", output)
        self.assertIn("--pages", output)

    def test_download_help_is_forwarded(self) -> None:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            exit_code = main(["help", "download"])

        output = buffer.getvalue()
        self.assertEqual(exit_code, 0)
        self.assertIn("--config", output)
        self.assertIn("--show-config-keys", output)

    def test_click_help_is_forwarded(self) -> None:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            exit_code = main(["help", "click"])

        output = buffer.getvalue()
        self.assertEqual(exit_code, 0)
        self.assertIn("--config", output)
        self.assertIn("--show-config-keys", output)

    def test_upload_modelscope_help_is_forwarded(self) -> None:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            exit_code = main(["help", "upload-modelscope"])

        output = buffer.getvalue()
        self.assertEqual(exit_code, 0)
        self.assertIn("--repo-id", output)
        self.assertIn("--local-path", output)


if __name__ == "__main__":
    unittest.main()
