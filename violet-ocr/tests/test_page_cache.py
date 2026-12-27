import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from page_cache import PageCache
import ocr_batch


class PageCacheTests(unittest.TestCase):
    def test_resume_sparse_work_only_with_matching_image_manifest(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "counts.json").write_text('{"1":3}')
            (root / "bench.json").write_text("[]")
            args = SimpleNamespace(
                folder=root, url="http://localhost", stream=True, page_cache="test"
            )
            batch = ocr_batch.Batch(args)
            dest = root / "images" / "1"
            dest.mkdir(parents=True)
            (dest / ".batch-owned").touch()
            a = "a" * 64 + ".avif"
            b = "b" * 64 + ".avif"
            keys = [a, a, b]
            self.assertEqual(batch.select_pages("1", dest, keys), [1, 3])
            for i in (1, 3):
                (dest / f"{i:04d}.avif").write_bytes(b"image")
            resumed = ocr_batch.Batch(args)
            self.assertEqual(resumed.select_pages("1", dest, keys), [1, 3])
            self.assertTrue(resumed.complete(dest, "1", resumed.plans["1"]))
            with self.assertRaises(ValueError):
                resumed.select_pages("1", dest, [a, b, a])
            (dest / ".page-keys.json").unlink()
            self.assertEqual(
                ocr_batch.Batch(args).select_pages("1", dest, keys), [1, 2, 3]
            )

    def test_mixed_and_full_hits_preserve_order_and_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            db = root / "pages.sqlite"
            cache = PageCache(db, "a")
            a = "a" * 64 + ".avif"
            b = "b" * 64 + ".avif"
            with self.assertRaises(ValueError):
                cache.plan(["bad.avif"])
            page = {"page": 1, "width": 2, "height": 3, "dialogues": ["A"]}
            cache.publish(cache.plan([a]), [page])
            self.assertEqual(PageCache(db, "b").plan([a]).needed, [1])
            self.assertEqual(cache.plan([a.replace("avif", "webp")]).needed, [1])
            plan = cache.plan([a, b, a, b])
            self.assertEqual(plan.needed, [2])
            self.assertEqual(plan.copies, {3: 1, 4: 2})
            img = root / "0002.avif"
            img.write_bytes(b"sample")
            config = SimpleNamespace(
                threshold=0.5,
                input_mode="pixels",
                avif_decoder="auto",
                imagecodecs_numthreads=1,
            )
            run = ocr_batch.turbo["ocr_work_turbo"]
            recognize = Mock(return_value=dict(page, page=2, dialogues=["B"]))
            with patch.dict(run.__globals__, recognize_page=recognize):
                for k in ("1", "2"):
                    result = run(
                        k, str(root), str(root), config, 1, Mock(), page_plan=plan
                    )
                    self.assertTrue(result.ok, result.error)
                    data = json.loads(Path(result.output_path).read_text())
                    self.assertEqual(data["articleId"], k)
                    self.assertEqual(data["totalPages"], 4)
                    pages = data["pages"]
                    self.assertEqual([p["page"] for p in pages], [1, 2, 3, 4])
                    self.assertEqual([p["dialogues"][0] for p in pages], list("ABAB"))
                    cache.publish(plan, pages)
                    img.unlink(missing_ok=True)
                    plan = cache.plan([a, b, a, b])
                    self.assertEqual(plan.needed, [])
            recognize.assert_called_once()

    def test_invalid_pages_never_published(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = PageCache(Path(folder) / "pages.sqlite", "test")
            keys = ["0" * 64 + ".avif"]
            with self.assertRaises(ValueError):
                cache.publish(cache.plan(keys), [{"page": 2}])
            self.assertEqual(cache.plan(keys).needed, [1])
