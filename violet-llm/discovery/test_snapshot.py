from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile
import json
import snapshot


class RestoreTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root/'restored'
        self.zip = self.root/'catalog.zip'
        self.meta = self.root/'manifest.json'

    def pack(self, name='lex-100k/data', bad_hash=False):
        plain = self.root/'test'
        plain.write_bytes(b'example')
        with ZipFile(self.zip, 'w') as z:
            z.write(plain,name)
        checksum = '0'*64 if bad_hash else snapshot.digest(plain)
        file = dict(bytes=plain.stat().st_size,sha256=checksum)
        archive = dict(bytes=self.zip.stat().st_size,sha256=snapshot.digest(self.zip),files={name:file})
        self.meta.write_text(json.dumps(dict(version=snapshot.VERSION,repository=snapshot.REPO,
                                              assets={'catalog.zip':archive})))
        pin = patch.object(snapshot,'MANIFEST',snapshot.digest(self.meta))
        pin.start()
        self.addCleanup(pin.stop)

    def restore(self):
        snapshot.restore(self.dest,self.root,True)

    def test_restore_is_atomic_and_does_not_replace(self):
        self.pack()
        self.restore()
        self.assertEqual((self.dest/'lex-100k/data').read_bytes(),b'example')
        with self.assertRaises(FileExistsError):
            self.restore()

    def test_changed_manifest(self):
        self.pack()
        self.meta.write_text('{}')
        with self.assertRaises(ValueError):
            self.restore()
        self.assertFalse(self.dest.exists())

    def test_damaged_archive(self):
        self.pack()
        self.zip.write_bytes(b'x')
        with self.assertRaises(ValueError):
            self.restore()
        self.assertFalse(self.dest.exists())

    def test_bad_member_hash(self):
        self.pack(bad_hash=True)
        with self.assertRaises(ValueError):
            self.restore()
        self.assertFalse(self.dest.exists())

    def test_member_escape(self):
        self.pack('../unsafe')
        with self.assertRaises(ValueError):
            self.restore()
        self.assertFalse(self.dest.exists())
        self.assertFalse((self.root/'unsafe').exists())
