"""Reuse validated TurboOCR pages for identical source hashes and renditions."""

import json
import re
import sqlite3
import zlib
from contextlib import closing
from dataclasses import dataclass


@dataclass
class PagePlan:
    keys: list[str]
    needed: list[int]
    cached: dict[int, dict]
    copies: dict[int, int]


class PageCache:
    def __init__(self, path, profile):
        self.path = path
        self.profile = profile
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS pages (profile TEXT, image TEXT, result BLOB NOT NULL,"
                " PRIMARY KEY(profile, image)) WITHOUT ROWID"
            )

    def plan(self, keys):
        if not keys or not all(
            re.fullmatch(r"[0-9a-f]{64}\.(avif|webp)", k) for k in keys
        ):
            raise ValueError("Invalid page key")
        plan = PagePlan(keys, [], {}, {})
        first = {}
        with closing(sqlite3.connect(self.path)) as db:
            for n, key in enumerate(keys, 1):
                if key in first:
                    plan.copies[n] = first[key]
                    continue
                first[key] = n
                row = db.execute(
                    "SELECT result FROM pages WHERE profile=? AND image=?",
                    (self.profile, key),
                ).fetchone()
                if row:
                    page = json.loads(zlib.decompress(row[0]))
                    plan.cached[n] = dict(page, page=n)
                else:
                    plan.needed.append(n)
        return plan

    def publish(self, plan, pages):
        if [p["page"] for p in pages] != list(range(1, len(plan.keys) + 1)):
            raise ValueError("Invalid OCR page order")
        rows = [
            (
                self.profile,
                plan.keys[n - 1],
                zlib.compress(json.dumps(pages[n - 1], ensure_ascii=False).encode(), 1),
            )
            for n in plan.needed
        ]
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany("INSERT OR IGNORE INTO pages VALUES (?,?,?)", rows)
