import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import rebuild_fscm as fscm


def index_bytes(records):
    text = bytearray()
    rows = bytearray()
    for key, line in records:
        rows += struct.pack(
            "<IIQIQI5f", key, 0, len(text), len(line), 0, 0, 0.9, 0, 0, 100, 20
        )
        text += line
    return (
        struct.pack("<8sIIQQ", b"FSCMMSG1", 1, 0, len(records), len(text)) + rows + text
    )


def write_raw(folder, key, lines):
    doc = {
        "articleId": str(key),
        "totalPages": 1,
        "pages": [
            {
                "page": 1,
                "dialogues": [
                    {"text": text, "confidence": 0.9, "bbox": [0, y, 100, y + 20]}
                    for y, text in enumerate(lines, 1)
                ],
            }
        ],
    }
    (folder / f"{key}.json").write_text(json.dumps(doc), encoding="utf8")


class RebuildTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.raw = self.root / "raw"
        self.raw.mkdir()
        self.merged = self.root / "raw-merged-v2"
        self.merged.mkdir()
        self.db = self.root / "merged-0.fscm"
        self.original = index_bytes([(2, b"old")])
        self.db.write_bytes(self.original)
        write_raw(self.raw, 2, ["old"])
        write_raw(self.merged, 2, ["old"])
        write_raw(self.raw, 1, ["new"])
        write_raw(self.raw, 3, [])
        self.candidate = index_bytes([(1, b"new"), (2, b"old")])

    def build(self, candidate, publish=True):
        def compress(cmd, check):
            self.assertTrue(check)
            inputs = Path(cmd[cmd.index("--raw-dir") + 1])
            self.assertEqual(
                json.loads((inputs / "1.json").read_bytes())["dialogueMergeVersion"], 2
            )
            self.assertEqual(
                (inputs / "2.json").read_bytes(), (self.merged / "2.json").read_bytes()
            )
            out = Path(cmd[cmd.index("--output-dir") + 1]) / "merged-0.fscm"
            out.write_bytes(candidate)

        with patch.object(fscm.subprocess, "run", side_effect=compress):
            return fscm.rebuild(
                self.raw, self.merged, self.db, Path(sys.executable), publish=publish
            )

    def test_preview_backup_and_relocated_old_text(self):
        preview = self.build(self.candidate, publish=False)
        self.assertEqual((preview["added"], preview["works"]), (1, 2))
        self.assertFalse(preview["published"])
        self.assertEqual(self.db.read_bytes(), self.original)
        result = self.build(self.candidate)
        self.assertTrue(result["published"])
        self.assertEqual(Path(result["backup"]).read_bytes(), self.original)
        self.assertEqual(self.db.read_bytes(), self.candidate)
        self.assertEqual(fscm.checksum(self.db), result["sha256"])

    def test_invalid_or_missing_data_never_replaces_the_index(self):
        for invalid in (
            self.candidate[:-1],
            index_bytes([(1, b"new"), (2, b"bad")]),
            index_bytes([(1, b"new")]),
            self.original,
        ):
            with self.assertRaises(ValueError):
                self.build(invalid)
            self.assertEqual(self.db.read_bytes(), self.original)
        self.assertFalse(list(self.root.glob("*.before-*.fscm")))

    def test_missing_source_detected_before_compression(self):
        (self.raw / "2.json").unlink()
        with self.assertRaisesRegex(ValueError, "covering"):
            self.build(self.candidate)
        self.assertEqual(self.db.read_bytes(), self.original)

    def test_failed_compression_leaves_previous_index(self):
        with patch.object(fscm.subprocess, "run", side_effect=OSError("failed")):
            with self.assertRaises(OSError):
                fscm.rebuild(
                    self.raw, self.merged, self.db, Path(sys.executable), publish=True
                )
        self.assertEqual(self.db.read_bytes(), self.original)
        self.assertFalse(list(self.root.glob(".rebuild-*")))

    def test_corrupt_backup_cannot_replace_the_live_index(self):
        def partial_copy(src, dst, size):
            dst.write(src.read(32))

        with patch.object(fscm.shutil, "copyfileobj", side_effect=partial_copy):
            with self.assertRaisesRegex(RuntimeError, "backup"):
                self.build(self.candidate)
        self.assertEqual(self.db.read_bytes(), self.original)
        self.assertFalse(list(self.root.glob("*.before-*.fscm")))
