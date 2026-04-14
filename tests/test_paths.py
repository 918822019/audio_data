from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from audio_data.paths import PROJECT_ROOT, ensure_directory, ensure_parent, resolve_path


class PathsTestCase(unittest.TestCase):
    def test_resolve_path_uses_project_root_for_relative_values(self) -> None:
        expected = PROJECT_ROOT / "config" / "state.json"
        self.assertEqual(resolve_path("config/state.json"), expected)

    def test_ensure_directory_creates_absolute_target(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "nested" / "downloads"
            result = ensure_directory(target)
            self.assertTrue(result.exists())
            self.assertTrue(result.is_dir())

    def test_ensure_parent_creates_parent_directories(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "nested" / "config" / "state.json"
            result = ensure_parent(target)
            self.assertEqual(result, target)
            self.assertTrue(target.parent.exists())


if __name__ == "__main__":
    unittest.main()
