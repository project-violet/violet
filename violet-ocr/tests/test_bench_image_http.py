import sys
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench_image_http import ORDER, partition


class ProtocolBenchmarkTests(unittest.TestCase):
    def test_assignment_is_balanced_and_disjoint(self):
        offers, plans = {}, {}
        for k, n, a1 in [("1", 275, 150), ("2", 307, 164), ("3", 288, 153)]:
            offers[k] = {"Hosts": ["a1"] * a1 + ["a2"] * (n - a1)}
            plans[k] = SimpleNamespace(
                keys=[f"{k}-{i}" for i in range(n)],
                needed=list(range(1, n + 1)),
            )
        rounds = partition(offers, plans)
        self.assertEqual(rounds, partition(offers, plans))
        totals = Counter()
        positions = Counter()
        for position, (v, group) in enumerate(zip(ORDER, rounds), 1):
            positions[v] += position
            totals[v] += sum(map(len, group.values()))
        self.assertEqual(totals, {"1.1": 290, "2": 290, "3": 290})
        self.assertEqual(set(positions.values()), {15})
        for k, plan in plans.items():
            self.assertEqual(sorted(i for g in rounds for i in g[k]), plan.needed)
            for host in ("a1", "a2"):
                counts = [
                    sum(offers[k]["Hosts"][n - 1] == host for n in group[k])
                    for group in rounds
                ]
                self.assertLessEqual(max(counts) - min(counts), 1)

    def test_cached_pages_skipped_and_duplicate_keys_rejected(self):
        plans = {"1": SimpleNamespace(keys=list(range(10)), needed=list(range(2, 11)))}
        offers = {"1": {"Hosts": ["a1"] * 10}}
        rounds = partition(offers, plans)
        self.assertNotIn(1, [i for g in rounds for i in g["1"]])
        with self.assertRaises(ValueError):
            partition(dict(offers, other=offers["1"]), dict(plans, other=plans["1"]))
