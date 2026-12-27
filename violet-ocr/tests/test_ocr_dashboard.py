import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ocr_dashboard as dashboard


class DashboardTests(unittest.TestCase):
    def test_recovery_partial_download_and_incomplete_log_tail(self):
        with tempfile.TemporaryDirectory() as path:
            folder = Path(path)
            (folder / "counts.json").write_text('{"1":2,"2":3}')
            (folder / "state.json").write_text(
                json.dumps(dict(phase="running", time=time.time(), downloads=["2"]))
            )
            partial = folder / "images" / "2"
            partial.mkdir(parents=True)
            (partial / "0001.avif").write_bytes(b"image")
            (partial / "0002.avif.part").write_bytes(b"partial")
            events = [
                dict(stage="failed", reason="timeout", error="private local path"),
                dict(stage="download", cached=1, duplicates=0),
                dict(stage="done", dialogues=7),
            ]
            (folder / "events.jsonl").write_text(
                "".join(
                    json.dumps(dict(row, id="1", pages=2, time=time.time())) + "\n"
                    for row in events
                )
                + '{"id":"2"'
            )
            with (
                patch.object(dashboard, "ready", return_value=True),
                patch.object(dashboard, "engine_status", return_value=[]),
                patch.object(dashboard, "gpu", return_value=None),
                patch.object(dashboard.time, "sleep", side_effect=StopIteration),
                self.assertRaises(StopIteration),
            ):
                dashboard.watch(folder, "http://localhost")
            result = json.loads(dashboard.snapshot)
            self.assertEqual((result["completed"], result["failures"]), (1, 0))
            self.assertEqual((result["dl"], result["ocr"], result["reused"]), (3, 2, 1))
            self.assertEqual(result["sample"], 0)
            self.assertNotIn(b"private local path", dashboard.snapshot)
