import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOL_DIR = Path(__file__).resolve().parent.parent / "toolbox" / "shipmates-isolate"
sys.path.insert(0, str(TOOL_DIR))

import isolate  # noqa: E402


class IsolateToolTests(unittest.TestCase):
    def test_validate_chunk_id_rejects_traversal(self) -> None:
        self.assertEqual(isolate.validate_chunk_id("chunk-01_a.b"), "chunk-01_a.b")
        for bad in ("", "../etc", "a/b", "chunk 1", "a;rm"):
            with self.assertRaises(ValueError):
                isolate.validate_chunk_id(bad)

    def test_web_provision_and_teardown_keep_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / ".shipmates" / "isolate"
            res = isolate.provision("chunk-web", "web", state_dir, None)
            self.assertEqual(res["driver"], "web")
            port = int(res["env"]["SHIPMATES_PORT"])
            self.assertGreater(port, 0)
            self.assertTrue(Path(res["env"]["SHIPMATES_DATA_DIR"]).is_dir())
            self.assertTrue(Path(res["env"]["SHIPMATES_EVIDENCE_DIR"]).is_dir())

            # Idempotent re-provision returns same manifest
            res2 = isolate.provision("chunk-web", "web", state_dir, None)
            self.assertEqual(res2["port"], port)
            self.assertEqual(len(isolate.list_manifests(state_dir)), 1)

            td = isolate.teardown("chunk-web", state_dir, keep_evidence=True)
            self.assertEqual(td["status"], "torn_down")
            self.assertFalse(Path(res["env"]["SHIPMATES_DATA_DIR"]).exists())
            self.assertTrue(Path(res["env"]["SHIPMATES_EVIDENCE_DIR"]).exists())
            self.assertEqual(isolate.list_manifests(state_dir), [])

            # Idempotent teardown
            td2 = isolate.teardown("chunk-web", state_dir)
            self.assertEqual(td2["status"], "already_clean")

    def test_ios_sim_provision_and_teardown_mocked(self) -> None:
        sim_list_json = json.dumps(
            {
                "devices": {
                    "com.apple.CoreSimulator.SimRuntime.iOS-18-0": [
                        {"name": "iPhone 16 Pro", "udid": "BASE-UDID-123", "isAvailable": True}
                    ]
                }
            }
        )
        calls: list[list[str]] = []

        def fake_run(cmd: list[str], check: bool = True):
            calls.append(cmd)
            if cmd[:3] == ["xcrun", "simctl", "list"]:
                return mock.Mock(stdout=sim_list_json, returncode=0)
            if cmd[:3] == ["xcrun", "simctl", "clone"]:
                return mock.Mock(stdout="CLONED-UDID-999\n", returncode=0)
            return mock.Mock(stdout="", returncode=0)

        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / ".shipmates" / "isolate"
            with mock.patch.object(isolate, "_run", side_effect=fake_run):
                res = isolate.provision("ios-01", "ios-sim", state_dir, "iPhone 16 Pro")
                self.assertEqual(res["env"]["SHIPMATES_SIM_UDID"], "CLONED-UDID-999")
                self.assertEqual(res["base_udid"], "BASE-UDID-123")

                td = isolate.teardown("ios-01", state_dir)
                self.assertEqual(td["status"], "torn_down")

        self.assertIn(["xcrun", "simctl", "clone", "BASE-UDID-123", "shipmates-ios-01"], calls)
        self.assertIn(["xcrun", "simctl", "boot", "CLONED-UDID-999"], calls)
        self.assertIn(["xcrun", "simctl", "shutdown", "CLONED-UDID-999"], calls)
        self.assertIn(["xcrun", "simctl", "delete", "CLONED-UDID-999"], calls)


if __name__ == "__main__":
    unittest.main()
