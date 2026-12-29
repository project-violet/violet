"""Small independent FSCM fixture for local work assignment."""
from pathlib import Path
import sqlite3
import struct
import tempfile
import unittest

from lex_works import blocks, scan, terms


class WorkScannerTest(unittest.TestCase):
    def test_changed_mapping_not_a_superset(self):
        with self.assertRaises(ValueError):
            terms({'사과':'사과'}, {'사과':'과일'})

    def test_overlaps_aliases_disjoint_runs_and_empty_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = {'가나':'가나','가나다라마바아자':'가나다라마바아자'}
            for name, lookup in [('base',base), ('new',{**base,'나나':'나나','다라':'가나'})]:
                db = sqlite3.connect(root/name)
                db.execute('create table lookup(word,tag)')
                db.executemany('insert into lookup values(?,?)',lookup.items())
                db.commit()
                db.close()
            data = [(10,4,'가나나나'),(30,1,'가 나'),(20,7,'다라'),(10,1,'다라'),
                    (10,4,'가나'),(40,1,'가나다라마바아자')]
            records, contents = bytearray(), bytearray()
            for work, page, text in data:
                raw = text.encode()
                records.extend(struct.pack('<II12xQI20x',work,page-1,len(contents),len(raw)))
                contents.extend(raw)
            src = root/'input'
            src.write_bytes(struct.pack('<8sI4xQQ',b'FSCMMSG1',1,len(data),len(contents))+records+contents)
            out = root/'out'
            scan(out,src,root/'base',root/'new')
            rows = {w:(n,r) for w,n,r in blocks(out/'pairs.bin')}
            self.assertEqual(rows[10], (3,[(0,3,3,2,1,1),(2,2,2,1,4,0)]))
            self.assertEqual(rows[20], (1,[(0,3,1,1,7,0)]))
            self.assertEqual(rows[30], (1,[]))
            self.assertEqual(rows[40], (1,[(0,0,2,1,1,1),(1,1,1,1,1,1)]))
            self.assertEqual((out/'counts.tsv').read_text().splitlines(),
                             ['2\t3\t1','1\t1\t0','1\t2\t1','3\t3\t0'])
