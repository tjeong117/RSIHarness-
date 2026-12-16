"""Offline checks for the separate, Qwen-only baseline comparison."""

from hashlib import sha256
from pathlib import Path
from statistics import stdev
from types import SimpleNamespace
import unittest

from experiments import controls, guided
from experiments.score import difference, usage
from rsi.artifacts import Harness
from rsi.benchmarks import ROOT
from rsi.ledger import QWEN
from rsi.loop import read


class ControlTest(unittest.TestCase):
    def test_missing_price_stays_separate(self):
        ledger = SimpleNamespace(
            calls={
                "returned": dict(
                    tag="bird/1/human/a/", cost=0.001, priced=True, input=21, output=8
                ),
                "timeout": dict(tag="bird/1/human/b/", cost=0.05, priced=False),
                "other": dict(tag="bird/1/regular/a/", cost=0.002, priced=True),
            }
        )
        self.assertEqual(
            usage(ledger, "bird", "human"),
            dict(calls=2, unpriced=1, reserved=0.05, cost=0.001, input=21, output=8),
        )

    def check_row(self, name, value):
        cases = read(ROOT / "experiments" / name / "split.json")["test"]
        bits = value["outcomes"]
        self.assertEqual(bits.keys(), cases.keys())
        scores = [sum(map(int, col)) for col in zip(*bits.values(), strict=True)]
        self.assertEqual(len(scores), 3)
        self.assertEqual(scores, value["scores"])
        self.assertEqual(sum(scores), value["solved"])
        self.assertEqual(value["tasks"], 3 * len(cases))
        self.assertAlmostEqual(value["accuracy"], sum(scores) / value["tasks"])
        self.assertAlmostEqual(value["sd"], stdev(scores) / len(cases))
        self.assertEqual(sum(value["errors"].values()), value["tasks"] - sum(scores))
        for tool, count in value["used_on_pass"].items():
            self.assertLessEqual(count, min(value["solved"], value["used"][tool]))

    def test_guided_comparison(self):
        guided_data = read(ROOT / "experiments/guided.json")
        main = read(ROOT / "experiments/controls.json")
        self.assertEqual(guided_data["model"], QWEN)
        self.assertEqual(
            sum(guided_data["providers"].values()), guided_data["total"]["calls"]
        )
        self.assertEqual(set(guided_data["benchmarks"]), {"jugs", "dyck"})
        for name, row in guided_data["benchmarks"].items():
            self.check_row(name, row)
            config = main["benchmarks"][name]["config"]
            self.assertEqual(row["config"]["protocol"], config["protocol"])
            self.assertEqual(row["config"]["snapshot"], config["snapshot"])
            self.assertEqual(
                row["config"]["prompt"], config["prompt"] + " " + guided.GUIDANCE
            )
        for k in guided_data["total"]:
            self.assertAlmostEqual(
                sum(r[k] for r in guided_data["benchmarks"].values()),
                guided_data["total"][k],
            )
        self.assertLessEqual(
            sum(
                d["total"][key]
                for d in (main, guided_data)
                for key in ("cost", "reserved")
            ),
            5,
        )

    def test_tool_boundaries(self):
        class Task:
            turns, output = ["Count"], str

            def tools(self):
                def describe_schema():
                    return "schema"

                def run_sql():
                    return "data"

                return [describe_schema, run_sql]

            def public(self, n):
                return {"value": 11}

            def grade(self, n, response):
                return response == "secret"

        task = Task()
        minimal = controls.ControlTask(task, "minimal")
        self.assertEqual([t.__name__ for t in minimal.tools()], ["describe_schema"])
        self.assertEqual(len(controls.ControlTask(task, "regular").tools()), 2)
        helper = controls.ControlTask(task, "javascript").tools()[-1]
        self.assertEqual(helper.name, "run_javascript")
        self.assertEqual(helper.function("return input.value + 1"), "12")
        self.assertEqual(helper.function("return Object.keys(input)"), '["value"]')
        self.assertTrue(helper.function("return process.env").startswith("Tool error:"))
        self.assertEqual(minimal.grade, task.grade)

    def test_controls_and_shared_arms(self):
        for bench in controls.BENCHES:
            snapshot = read(ROOT / "experiments" / bench / "freeze.json")
            arms = controls.arms_for(bench, snapshot)
            self.assertEqual(arms["regular"], Harness(prompt=controls.FORMAT[bench]))
            self.assertEqual(arms["human"].model_dump(), snapshot["baseline"])
            self.assertEqual(
                arms.get("frozen", arms["human"]).model_dump(), snapshot["selected"]
            )
            self.assertEqual("minimal" in arms, bench != "bfcl")
            self.assertEqual("javascript" in arms, bench in ("jugs", "dyck"))
            self.assertEqual("frozen" in arms, bench != "bird")

    def test_portable_control_results(self):
        data = read(ROOT / "experiments/controls.json")
        self.assertEqual(data["model"], QWEN)
        self.assertEqual(set(data["benchmarks"]), set(controls.BENCHES))
        self.assertEqual(sum(data["providers"].values()), data["total"]["calls"])
        for k in data["total"]:
            self.assertAlmostEqual(
                sum(b[k] for b in data["benchmarks"].values()), data["total"][k]
            )
        for name, bench in data["benchmarks"].items():
            pkg = ROOT / "experiments" / name
            frozen = read(pkg / "freeze.json")
            config, results = bench["config"], bench["results"]
            self.assertEqual(config["snapshot"], frozen["sha256"])
            self.assertEqual(config["prompt"], controls.FORMAT[name])
            self.assertEqual(
                config["protocol"],
                sha256(Path(controls.__file__).read_bytes()).hexdigest(),
            )
            self.assertEqual(config["arms"], list(controls.arms_for(name, frozen)))
            self.assertEqual(list(results), config["arms"])
            for k in data["total"]:
                self.assertAlmostEqual(sum(a[k] for a in results.values()), bench[k])
            end = "frozen" if "frozen" in results else "human"
            for key, value in results.items():
                self.check_row(name, value)
                if key != end:
                    self.assertEqual(
                        value["to_frozen"],
                        difference(value["outcomes"], results[end]["outcomes"]),
                    )
