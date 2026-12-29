import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from coreml.run import Engine, choose_det_shape, choose_width, decode_ctc, tile_spans, work_images


class CoreMlRunTests(unittest.TestCase):
    def test_work_images_sorts_pages_and_ignores_partial_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ("2.png", "0001.avif", "0003.avif.part"):
                (folder / name).touch()
            self.assertEqual([n for n, _ in work_images(folder)], [1, 2])

    def test_work_images_rejects_missing_and_duplicate_pages(self):
        for names in [(), ("2.jpg",), ("0.jpg",), ("1.jpg", "3.jpg"), ("1.jpg", "0001.avif")]:
            with self.subTest(names=names), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                for name in names:
                    (folder / name).touch()
                with self.assertRaises(ValueError):
                    work_images(folder)

    def test_detection_shape_follows_page_orientation(self):
        self.assertEqual(choose_det_shape(2880, 2030), (2560, 1792))
        self.assertEqual(choose_det_shape(2030, 2880), (1792, 2560))
        self.assertEqual(choose_det_shape(1000, 1000), (2560, 2560))

    def test_width_uses_next_bucket_and_caps_at_largest(self):
        self.assertEqual(choose_width(160, [160, 320]), 160)
        self.assertEqual(choose_width(161, [160, 320]), 320)
        self.assertEqual(choose_width(999, [160, 320]), 320)

    def test_tiles_cover_long_pages_once(self):
        self.assertEqual(tile_spans(2000, 1000), [(0, 2000, 0, 2000)])
        spans = tile_spans(10000, 1000)
        self.assertEqual((spans[0][0], spans[-1][1]), (0, 10000))
        for before, after in zip(spans, spans[1:]):
            self.assertEqual(before[1], after[0])
            self.assertGreater(before[3], after[2])

    def test_ctc_merges_repeats_but_keeps_letters_split_by_blank(self):
        text, confidence = decode_ctc([1, 1, 0, 1, 2], [0.5, 0.9, 1, 0.7, 0.9], ["", "가", "나"])
        self.assertEqual(text, "가가나")
        self.assertAlmostEqual(confidence, 0.7)
        self.assertEqual(decode_ctc([0, 0], [1, 1], ["", "가"]), ("", 0.0))

    def test_doubtful_lines_are_read_again_and_best_text_wins(self):
        passes = [
            {0: ("확실", 0.95), 1: ("흐릿", 0.6), 2: ("", 0.0)},
            {1: ("또렷", 0.92), 2: ("소음", 0.3)},
            {2: ("소음", 0.4)},
        ]
        asked = []

        class Stub(Engine):
            def __init__(self):
                pass

            def read_lines(self, image, boxes, numbers, padding):
                asked.append(list(numbers))
                return [(n, *passes[len(asked) - 1][n]) for n in numbers]

        box = [[0, 0], [9, 0], [9, 9], [0, 9]]
        results = Stub().recognize(None, [box, box, box], 0.5)
        self.assertEqual(asked, [[0, 1, 2], [1, 2], [2]])
        self.assertEqual([item["text"] for item in results], ["확실", "또렷"])


if __name__ == "__main__":
    unittest.main()
