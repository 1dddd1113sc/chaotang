"""Run the offline synthetic test for chancellor succession and proposal approval."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SPEC = importlib.util.spec_from_file_location(
    "chaotang_public_smoke_test", ROOT / "tests" / "test_public_smoke.py"
)
if SPEC is None or SPEC.loader is None:
    raise SystemExit("Could not load the public synthetic test.")

test_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(test_module)
suite = unittest.defaultTestLoader.loadTestsFromName(
    "test_chancellor_replaced_before_approval", test_module.PublicSmokeTest
)
result = unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(not result.wasSuccessful())
