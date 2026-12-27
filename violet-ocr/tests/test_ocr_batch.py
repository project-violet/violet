import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ocr_batch
from ocr_batch import parse_args


class BatchTests(unittest.TestCase):
    def test_verified_redirect_moves_one_existing_work_and_survives_resume(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(ocr_batch, "ROOT", Path(folder)),
        ):
            root = Path(folder)
            (root / "counts.json").write_text('{"1":1,"2":1,"3":1,"4":1}')
            (root / "bench.json").write_text("[]")
            (root / "priority_ids.json").write_text("[4,3]")
            (root / "priority_redirects.json").write_text('{"4":[1],"3":[1]}')
            args = SimpleNamespace(
                folder=root,
                url="http://localhost",
                sample=False,
                skip_unavailable=True,
                download_workers=1,
            )
            batch = ocr_batch.Batch(args)
            fetched = []

            def fetch(key):
                fetched.append(key)
                if key in ("4", "3"):
                    target = "1" if key == "4" else "2"
                    batch.event(
                        key,
                        "failed",
                        reason="gallery id mismatch",
                        error=f"gallery ID mismatch: requested {key}, got {target}",
                    )
                    return None
                return root

            batch.fetch = fetch
            batch.recognize = lambda key, dest: True
            with (
                patch.dict(ocr_batch.turbo, server_ready=lambda _: True),
                patch(
                    "ocr_batch.shutil.disk_usage",
                    return_value=SimpleNamespace(free=100 * 2**30),
                ),
            ):
                self.assertEqual(batch.run(), "finished")
            self.assertEqual(fetched, ["4", "1", "3", "2"])
            self.assertEqual(batch.priority, {"1", "3"})
            resumed = ocr_batch.Batch(args)
            self.assertEqual(resumed.pending_keys(), ["1", "2"])
            self.assertEqual(resumed.promoted, {"4": "1"})

    def test_priority_only_reorders_pending_works_and_ignores_sample(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(ocr_batch, "ROOT", Path(folder)),
        ):
            root = Path(folder)
            (root / "counts.json").write_text(
                json.dumps({str(i): 1 for i in range(1, 9)})
            )
            (root / "bench.json").write_text("[5, 1, 4]")
            (root / "priority_ids.json").write_text('[1, "4", 1, 3, 6, 7, 8, 999]')
            (root / "raw").mkdir()
            (root / "raw/6.json").write_text("{}")
            (root / "events.jsonl").write_text(
                '{"id":"7","stage":"failed","reason":"404"}\n'
                '{"id":"8","stage":"failed","reason":"gallery id mismatch"}\n'
            )
            for name in ("images/1", "tmp/2"):
                dest = root / name
                dest.mkdir(parents=True)
                (dest / "0001.png").write_bytes(b"cached")
            args = SimpleNamespace(
                folder=root, url="http://localhost", sample=False, skip_unavailable=True
            )
            batch = ocr_batch.Batch(args)
            self.assertEqual(batch.pending_keys(), ["1", "4", "3", "2", "5"])
            self.assertEqual(batch.priority_done, {"6"})
            self.assertNotIn("999", batch.priority)
            args.sample = True
            sample = ocr_batch.Batch(args)
            self.assertEqual(sample.pending_keys(), ["5", "1", "4"])
            self.assertFalse(sample.priority)

    def test_ready_priority_work_passes_waiting_normal_work(self):
        import threading

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(ocr_batch, "ROOT", Path(folder)),
        ):
            root = Path(folder)
            (root / "counts.json").write_text(
                json.dumps({str(i): 1 for i in range(1, 7)})
            )
            (root / "bench.json").write_text("[]")
            (root / "priority_ids.json").write_text("[6, 5]")
            batch = ocr_batch.Batch(
                SimpleNamespace(
                    folder=root,
                    url="http://localhost",
                    sample=False,
                    download_workers=3,
                )
            )
            started = {str(k): threading.Event() for k in range(1, 7)}
            processed = []

            def fetch(key):
                started[key].set()
                # While OCR handles 6, first 4 and then 5 enter the ready queues.
                # Keep 3 and 2 busy until the batch has started the final download.
                wait_for = {"4": "3", "5": "2", "3": "1", "2": "1"}.get(key)
                if wait_for:
                    self.assertTrue(started[wait_for].wait(5))
                return root

            def recognize(key, dest):
                processed.append(key)
                self.assertTrue(started["1"].wait(5))
                return True

            batch.fetch, batch.recognize = fetch, recognize
            with (
                patch.dict(ocr_batch.turbo, server_ready=lambda _: True),
                patch(
                    "ocr_batch.shutil.disk_usage",
                    return_value=SimpleNamespace(free=100 * 2**30),
                ),
            ):
                self.assertEqual(batch.run(), "finished")
            self.assertEqual(processed[:2], ["6", "5"])
            self.assertCountEqual(processed, started.keys())

    def test_downloads_refill_while_ocr_is_busy(self):
        import threading

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(ocr_batch, "ROOT", Path(folder)),
        ):
            root = Path(folder)
            (root / "counts.json").write_text('{"1":1,"2":1,"3":1,"4":1}')
            (root / "bench.json").write_text("[]")
            batch = ocr_batch.Batch(
                SimpleNamespace(
                    folder=root,
                    url="http://localhost",
                    sample=False,
                    download_workers=1,
                )
            )
            third = threading.Event()
            processed = []

            def fetch(key):
                if key == "2":
                    third.set()
                return root

            def recognize(key, dest):
                if not processed:
                    self.assertTrue(third.wait(3))
                processed.append(key)
                return True

            batch.fetch = fetch
            batch.recognize = recognize
            with (
                patch.dict(ocr_batch.turbo, server_ready=lambda _: True),
                patch(
                    "ocr_batch.shutil.disk_usage",
                    return_value=SimpleNamespace(free=100 * 2**30),
                ),
            ):
                self.assertEqual(batch.run(), "finished")
            self.assertEqual(processed, ["4", "3", "2", "1"])

    def test_batch_reuses_complete_cache_and_preserves_unowned_files(self):
        from PIL import Image

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(ocr_batch, "ROOT", Path(folder)),
        ):
            root = Path(folder)
            (root / "counts.json").write_text('{"1":1,"2":1,"3":1}')
            (root / "bench.json").write_text("[]")
            for rel in ("tmp/1", "images/2", "images/3"):
                dest = root / rel
                dest.mkdir(parents=True)
                Image.new("RGB", (10, 10)).save(dest / "0001.png")
            (root / "images/3/.batch-owned").touch()
            batch = ocr_batch.Batch(
                SimpleNamespace(
                    folder=root,
                    url="http://localhost",
                    clean=True,
                    sample=False,
                    workers=1,
                )
            )
            with (
                patch.dict(ocr_batch.turbo, server_ready=lambda _: True),
                patch.object(
                    ocr_batch.turbo["TurboOcrClient"],
                    "_post_json",
                    return_value={"results": []},
                ),
                patch(
                    "ocr_batch.shutil.disk_usage",
                    return_value=SimpleNamespace(free=100 * 2**30),
                ),
            ):
                self.assertEqual(batch.run(), "finished")
                self.assertEqual(batch.run(), "finished")
            self.assertTrue((root / "tmp/1/0001.png").exists())
            self.assertTrue((root / "images/2/0001.png").exists())
            self.assertFalse((root / "images/3").exists())
            self.assertEqual(len(list((root / "raw").glob("*.json"))), 3)
            self.assertEqual(len((root / "events.jsonl").read_text().splitlines()), 6)

    def test_preset_defaults_allow_worker_and_url_overrides(self):
        args = parse_args(
            [
                "batch",
                "--preset",
                "8x32",
                "--workers",
                "4",
                "--file-retries",
                "2",
                "--url",
                "http://localhost:9000",
            ]
        )
        self.assertEqual((args.download_workers, args.file_workers), (8, 32))
        self.assertEqual((args.workers, args.file_retries), (4, 2))
        self.assertEqual(args.url, "http://localhost:9000")
        self.assertTrue(args.stream and args.report_activity)
        self.assertEqual(parse_args(["batch", "--july-workers"]).preset, "8x32")
        self.assertFalse(parse_args(["batch"]).stream)

    def test_full_batch_does_not_require_benchmark_sample(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "counts.json").write_text('{"1":1}')
            self.assertEqual(ocr_batch.Batch(ocr_batch.parse_args([folder])).sample, [])
            with self.assertRaisesRegex(ValueError, "bench.json"):
                ocr_batch.Batch(ocr_batch.parse_args([folder, "--sample"]))
