"""Audit the portable study without an API key, dataset download or model call."""

from pathlib import Path
from statistics import stdev
from tempfile import TemporaryDirectory
import unittest

from rsi.__main__ import BENCHES, fingerprint, open_frozen
from rsi.benchmarks import ROOT
from rsi.loop import compare, read, save
from rsi.report import paired

STUDY = ROOT / "experiments"


class EvidenceTest(unittest.TestCase):
    def test_frozen_executors_and_splits(self):
        for bench, world in BENCHES.items():
            folder = STUDY / bench
            split = read(folder / "split.json")
            self.assertFalse(split["dev"].keys() & split["test"].keys())
            result = read(folder / "results.json")
            path = folder / "freeze.json"
            frozen = open_frozen(path, fingerprint(bench, split))
            self.assertEqual(frozen["baseline"]["prompt"], world.prompt)
            self.assertEqual(read(path)["sha256"], result["snapshot_sha256"])
            self.assertEqual(
                result["development"]["outcomes"].keys(), split["dev"].keys()
            )
            self.assertEqual(result["outcomes"].keys(), split["test"].keys())

    def test_tampered_snapshot(self):
        folder = STUDY / "jugs"
        altered = read(folder / "freeze.json")
        altered["selected"]["memory"] = "unexpected edit"
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "freeze.json"
            save(path, altered)
            with self.assertRaises(ValueError):
                open_frozen(path, altered["runtime"])

    def test_development_promotions(self):
        for bench in BENCHES:
            path = STUDY / bench
            snapshot = read(path / "freeze.json")
            dev = read(path / "results.json")["development"]

            def batch(index):
                return {
                    k: {"correct": flags[index] == "1"}
                    for k, flags in dev["outcomes"].items()
                }

            parent = 0
            for step in dev["rounds"]:
                self.assertEqual(step["parent"], parent)
                n = step["round"]
                change = compare(batch(parent), batch(n))
                for key, expected in change.items():
                    self.assertEqual(step[key], expected)
                self.assertEqual(
                    step["after"]["solved"],
                    sum(x["correct"] for x in batch(n).values()),
                )
                if change["accept"]:
                    parent = n
            self.assertEqual(parent, snapshot["round"])
            self.assertEqual(
                snapshot["end"]["solved"],
                sum(x["correct"] for x in batch(parent).values()),
            )

    def test_repeated_scores_and_costs(self):
        record = read(STUDY / "study.json")
        costs = [a["cost"] for a in record["extras"].values()]
        for bench in BENCHES:
            result = read(STUDY / bench / "results.json")
            rows = {
                k: [list(map(int, arm)) for arm in pair]
                for k, pair in result["outcomes"].items()
            }
            arms = result["totals"]
            for i, arm in enumerate(arms.values()):
                scores = [sum(row[i][j] for row in rows.values()) for j in range(3)]
                self.assertEqual(arm["scores"], scores)
                self.assertEqual(arm["solved"], sum(scores))
                self.assertEqual(arm["tasks"], 3 * len(rows))
                self.assertAlmostEqual(arm["sd"], stdev(scores) / len(rows))
                self.assertAlmostEqual(arm["accuracy"], sum(scores) / arm["tasks"])
            if len(arms) == 2:
                self.assertEqual(result["paired"], paired(rows))
                for key, values in [("gains", (0, 1)), ("losses", (1, 0))]:
                    self.assertEqual(
                        result[key],
                        sum(t == values for row in rows.values() for t in zip(*row)),
                    )
            else:
                self.assertIsNone(result["paired"])
            for key in ("cost", "calls", "input", "output"):
                self.assertAlmostEqual(
                    sum(a[key] for a in arms.values()), result["test"][key]
                )
            costs.extend([result["development"]["cost"], result["test"]["cost"]])
        self.assertAlmostEqual(record["total"]["cost"], sum(costs))
