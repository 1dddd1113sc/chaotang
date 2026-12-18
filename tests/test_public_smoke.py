from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


class PublicSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="yzg2-public-smoke-")
        runtime = Path(cls._tmp.name)
        cls._env = patch.dict(
            os.environ,
            {
                "YZG2_ROOT": str(ROOT),
                "YZG2_SAVE_DIR": str(runtime / "saves"),
                "YZG2_WRITE_ROOT": str(runtime / "runtime"),
                "YZG2_MEM_DIR": str(runtime / "memory"),
                "YZG2_JOURNAL": str(runtime / "world_journal.jsonl"),
                "YZG2_GW_LEDGER": str(runtime / "gateway-ledger"),
                "YZG2_API_MOCK": "1",
                "YZG2_API_TOKEN": "smoke-token",
                "YZG2_NO_HISTORY": "1",
            },
            clear=False,
        )
        cls._env.start()

    @classmethod
    def tearDownClass(cls):
        cls._env.stop()
        cls._tmp.cleanup()

    def test_mock_agent_runs_without_save_data(self):
        from yzg2_agent import Agent, MockLLM

        agent = Agent("shiguan", MockLLM(reply="臣谨录之。"))
        response = agent.chat("今日有何可记？")

        self.assertTrue(response.ok)
        self.assertEqual(response.reply, "臣谨录之。")
        self.assertEqual(response.staged, [])

    def test_unknown_action_is_rejected_by_rule_layer(self):
        import actions

        ok, reason = actions.validate({"action": "not_a_real_action"}, {})

        self.assertFalse(ok)
        self.assertIn("未知动作", reason)

    def test_save_store_version_snapshot_and_rollback(self):
        import save_store

        first = {"data_100": "first", "title_100": json.dumps({"s_time": 1})}
        second = {"data_100": "second", "title_100": json.dumps({"s_time": 2})}

        doc1 = save_store.save("smoke", first, label="first")
        doc2 = save_store.save("smoke", second, label="second", expect_rev=1)

        self.assertEqual(doc1["rev"], 1)
        self.assertEqual(doc2["rev"], 2)
        self.assertEqual(save_store.load("smoke")["arch"]["data_100"], "second")
        self.assertEqual(len(save_store.snapshots("smoke")), 1)

        with self.assertRaises(save_store.SaveConflict):
            save_store.save("smoke", first, expect_rev=1)

        rolled = save_store.rollback("smoke")
        self.assertEqual(rolled["rev"], 3)
        self.assertEqual(save_store.load("smoke")["arch"]["data_100"], "first")

    def test_api_smoke_without_reference_pack(self):
        import yzg2_agent.api as api

        api.MOCK_MODE = True

        class QuietHandler(api.ApiHandler):
            def log_message(self, _format, *_args):
                pass

        server = api.GameHTTPServer(("127.0.0.1", 0), QuietHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_address[1]}"

        def get(path):
            request = urllib.request.Request(
                base + path,
                headers={"X-YZG2-Token": "smoke-token"},
            )
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.load(response)

        try:
            status, health = get("/api/health")
            self.assertEqual(status, 200)
            self.assertTrue(health["ok"])
            self.assertTrue(health["mock"])

            status, court = get("/api/court")
            self.assertEqual(status, 200)
            self.assertEqual(len(court["court"]), 5)

            status, slots = get("/api/save/slots")
            self.assertEqual(status, 200)
            self.assertEqual(slots["slots"], [])

            status, summary = get("/api/state/summary")
            self.assertEqual(status, 200)
            self.assertTrue(summary["ok"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
