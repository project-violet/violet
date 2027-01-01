import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest

import numpy as np

from append_fscm import HEADER, RECORD, extract
from refresh_fscm import activate, copy_catalog


def packed(items):
    records = np.zeros(len(items), dtype=RECORD)
    text = b''
    for i,(work,chunk) in enumerate(items):
        records[i]['id'] = work
        records[i]['off'] = len(text)
        records[i]['size'] = len(chunk)
        text += chunk
    return HEADER.pack(b'FSCMMSG1',1,0,len(items),len(text)) + records.tobytes() + text


class RefreshTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source, self.delta = self.root/'full', self.root/'delta'
        self.old = [(30,b'abc'),(30,b'defg')]
        self.sha = hashlib.sha256(packed(self.old)).hexdigest()

    def test_extracts_all_new_lines_even_for_lower_work_ids(self):
        new = [(1,b'add'),(40,b'more'),(1,b'again')]
        data = packed(self.old+new)
        self.source.write_bytes(data)
        self.assertEqual(extract(self.source,2,self.sha,self.delta),(hashlib.sha256(data).hexdigest(),5))
        self.assertEqual(self.delta.read_bytes(),packed(new))

    def test_noop_and_changed_source(self):
        self.source.write_bytes(packed(self.old))
        self.assertIsNone(extract(self.source,2,self.sha,self.delta))
        self.assertFalse(self.delta.exists())
        self.source.write_bytes(packed([(30,b'xbc'),self.old[1],(40,b'new')]))
        with self.assertRaisesRegex(ValueError,'Existing OCR changed'):
            extract(self.source,2,self.sha,self.delta)

    def test_truncated_file(self):
        self.source.write_bytes(packed(self.old)[:-1])
        with self.assertRaisesRegex(ValueError,'length'):
            extract(self.source,2,self.sha,self.delta)

    def test_publish_keeps_prior_directory(self):
        link = self.root/'current'
        old, new = self.root/'old', self.root/'new'
        old.mkdir()
        new.mkdir()
        link.symlink_to(old)
        activate(new,old,link)
        self.assertTrue(old.is_dir())
        self.assertEqual(link.resolve(),new.resolve())
        with self.assertRaises(ValueError):
            activate(old,old,link)

    def test_database_backup_sees_committed_wal_rows(self):
        db = sqlite3.connect(self.source)
        self.addCleanup(db.close)
        db.executescript('PRAGMA journal_mode=WAL; CREATE TABLE HitomiColumnModel(Id INTEGER);'
                         'INSERT INTO HitomiColumnModel VALUES(1);')
        copy_catalog(self.delta,self.source,None)
        copy = sqlite3.connect(self.delta)
        self.addCleanup(copy.close)
        self.assertEqual(copy.execute('SELECT Id FROM HitomiColumnModel').fetchall(),[(1,)])

    def test_renumbering_does_not_swap_names(self):
        from refresh_groups import align
        labels,pairs = align(np.array([0,0,1,1]),np.array([1,1,0,0]),2)
        self.assertEqual(labels.tolist(),[0,0,1,1])
        self.assertEqual(pairs,[(0,1.),(1,1.)])
