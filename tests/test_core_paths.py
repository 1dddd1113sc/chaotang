from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import paths


class SavePathMigrationTest(unittest.TestCase):
    def test_override_skips_migration(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            legacy = root / "RoyalLineage" / "saves"
            legacy.mkdir(parents=True)
            (legacy / "game_100.json").write_text("legacy", encoding="utf-8")
            override = root / "custom"

            with patch.dict(
                os.environ,
                {"APPDATA": str(root), "YZG2_SAVE_DIR": str(override)},
                clear=False,
            ):
                self.assertEqual(paths.save_dir(), override)

            self.assertFalse((root / "Chaotang").exists())

    def test_legacy_save_is_copied_without_removing_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            legacy = root / "RoyalLineage" / "saves"
            legacy.mkdir(parents=True)
            (legacy / "game_100.json").write_text('{"rev": 3}', encoding="utf-8")
            snapshots = legacy / "snapshots" / "game_100"
            snapshots.mkdir(parents=True)
            (snapshots / "rev-2.json").write_text("snapshot", encoding="utf-8")

            with patch.dict(
                os.environ,
                {"APPDATA": str(root), "YZG2_SAVE_DIR": ""},
                clear=False,
            ):
                current = paths.save_dir()

            self.assertEqual(current, root / "Chaotang" / "saves")
            self.assertEqual(
                (current / "game_100.json").read_text(encoding="utf-8"),
                '{"rev": 3}',
            )
            self.assertEqual(
                (current / "snapshots" / "game_100" / "rev-2.json").read_text(
                    encoding="utf-8"
                ),
                "snapshot",
            )
            self.assertTrue((legacy / "game_100.json").is_file())

    def test_existing_current_directory_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            legacy = root / "RoyalLineage" / "saves"
            current = root / "Chaotang" / "saves"
            legacy.mkdir(parents=True)
            current.mkdir(parents=True)
            (legacy / "game_100.json").write_text("legacy", encoding="utf-8")
            (current / "game_100.json").write_text("current", encoding="utf-8")

            with patch.dict(
                os.environ,
                {"APPDATA": str(root), "YZG2_SAVE_DIR": ""},
                clear=False,
            ):
                resolved = paths.save_dir()

            self.assertEqual(resolved, current)
            self.assertEqual(
                (current / "game_100.json").read_text(encoding="utf-8"),
                "current",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
