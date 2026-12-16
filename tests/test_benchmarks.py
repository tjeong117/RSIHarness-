"""Use the pinned synthetic APIs and data. No inference calls."""

import ast
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import json
from contextlib import asynccontextmanager
from unittest.mock import patch
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from rsi.artifacts import Harness
from rsi.benchmarks import ROOT, bfcl, bird, dyck, jugs
from rsi.benchmarks.heldout import fresh_cases
from rsi.diagnostics import SimCall, replay, simulator_tool
from rsi.__main__ import BENCHES, run
from rsi.loop import read, save


def split(name):
    return read(ROOT / "experiments" / name / "split.json")


class PrivateReplayTest(unittest.IsolatedAsyncioTestCase):
    async def test_new_manifest_replay_and_resume(self):
        tools_seen = []

        def model(messages, info):
            tools_seen.append({t.name for t in info.function_tools})
            return ModelResponse(
                parts=[ToolCallPart("submit", {"moves": ["fill B", "pour B->A"]})]
            )

        @asynccontextmanager
        async def local(ledger, learn):
            self.assertFalse(learn)
            yield FunctionModel(model), None

        with TemporaryDirectory() as tmp, patch("rsi.__main__.models", local):
            out = Path(tmp)
            cases = out / "private.json"
            save(cases, [{"jug_capacities": [3, 5, 7], "target": 2}])
            with self.assertRaises(ValueError):
                await run("learn", "jugs", out, 1, 4, cases)
            for _ in range(2):
                await run("replay", "jugs", out, 1, 4, cases)
            self.assertEqual(len(tools_seen), 6)
            self.assertEqual(sum("solve_jugs" in names for names in tools_seen), 3)
            result = read(out / "jugs/report.json")
            self.assertEqual(result["totals"]["selected"]["solved"], 3)
            save(cases, [{"jug_capacities": [3, 5, 7], "target": 1}])
            with self.assertRaisesRegex(ValueError, "Configuration mismatch"):
                await run("replay", "jugs", out, 1, 4, cases)

    def test_reject_reused_and_invalid_external_cases(self):
        with TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "extra.json"
            for name in BENCHES:
                plan = split(name)
                for group in plan.values():
                    save(manifest, [next(iter(group.values()))])
                    with self.assertRaises(ValueError):
                        fresh_cases(name, manifest, plan)
            for invalid in ([], [-1], [0, "0"], ["../../other"]):
                save(manifest, invalid)
                with self.assertRaises(ValueError):
                    fresh_cases("dyck", manifest, split("dyck"))


class DataTest(unittest.TestCase):
    def test_simulator_replay_rebuilds_prefix_without_changing_scores(self):
        # Build a development fixture from the pinned API calls, then damage one field.
        key = "multi_turn_base_152"
        world = bfcl.BFCL(key)
        turns = []
        for commands in world.expected:
            calls = []
            for command in commands:
                expr = ast.parse(command, mode="eval").body
                kwargs = {k.arg: ast.literal_eval(k.value) for k in expr.keywords}
                calls.append(SimCall(tool=expr.func.id, args=kwargs))
            turns.append(
                dict(
                    error="",
                    trace=[
                        dict(type="tool-call", tool=c.tool, value=json.dumps(c.args))
                        for c in calls
                    ],
                )
            )
        self.assertEqual(replay(world, turns, 2), {"verdict": "pass"})
        args = dict(calls[-1].args, description="deliberately different")
        turns[2]["trace"][-1]["value"] = json.dumps(args)
        turns[2]["error"] = "state mismatch: ticket_queue"
        cards = {key: dict(error=turns[2]["error"], turn=2)}
        events = []
        tool = simulator_tool({key: world}, {key: {"turns": turns}}, cards, events)
        diagnosis = cards[key]["replay"]
        self.assertTrue(any(f.endswith(".description") for f in diagnosis["fields"]))
        self.assertEqual(tool(key, 2, calls)["verdict"], "pass")
        self.assertEqual(tool(key, 2, [])["verdict"], "empty turn")
        self.assertIn("error", tool("held_out", 2, []))
        self.assertIn("error", tool(key, -1, []))
        self.assertIn("error", tool(key, 2, [SimCall(tool="grade", args={})]))
        self.assertEqual(world.responses, [])
        self.assertEqual(replay(world, turns, 2), diagnosis)
        self.assertEqual(events[0], dict(replay=key, turn=2, verdict="pass"))

    def test_frozen_helpers_without_qwen(self):
        """Separate algorithm quality from whether Qwen uses and submits its result."""
        for bench in ("jugs", "dyck"):
            snapshot = read(ROOT / "experiments" / bench / "freeze.json")
            program = Harness(**snapshot["selected"]).program
            for case in split(bench)["test"].values():
                world = BENCHES[bench](case)
                output = json.loads(program.run(world.public(0)))
                if bench == "jugs":
                    answer = jugs.Plan(moves=output["moves"])
                else:
                    answer = dyck.Completion(closers=output["answer"])
                self.assertEqual(world.grade(0, answer), "")

    def test_disjoint(self):
        for bench in BENCHES:
            plan = split(bench)
            self.assertFalse(plan["test"].keys() & plan["dev"].keys())
        puzzles = split("jugs")
        self.assertEqual(
            40,
            len(
                {
                    tuple(sorted(p["jug_capacities"]))
                    for part in puzzles.values()
                    for p in part.values()
                }
            ),
        )
        rows = bird.dataset()[0]
        dev, test = (
            {rows[key]["db_id"] for key in split("bird")[s]} for s in ("dev", "test")
        )
        self.assertFalse(dev & test)

    def test_jug_verifier(self):
        task = jugs.Jugs({"jug_capacities": [3, 5, 7], "target": 2})
        self.assertEqual(
            task.replay(["fill B", "pour B->A"]),
            (True, [(0, 0, 0), (0, 5, 0), (3, 2, 0)]),
        )
        self.assertNotEqual(task.grade(0, jugs.Plan(moves=["fill B"])), "")
        self.assertIn("legal", task.tools()[0](["pour C->C"]))

    def test_dyck_length_shift_and_exact_match(self):
        for stage, cases in split("dyck").items():
            for key in cases:
                task = dyck.Dyck(key)
                self.assertEqual(len(task.prefix.split()) >= 50, stage == "test")
                self.assertEqual(set(task.public(0)), {"prefix"})
                self.assertEqual(
                    task.grade(0, dyck.Completion(closers=task.target)), ""
                )
                self.assertTrue(
                    task.grade(0, dyck.Completion(closers=task.target + "]"))
                )

    def test_sql(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "fixture.db"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE scores(i int)")
            db.close()
            for statement in (
                "DROP TABLE scores",
                "ATTACH ':memory:' AS scratch",
                "PRAGMA user_version=15",
            ):
                with self.assertRaises(sqlite3.Error):
                    bird.query(path, statement, 10, 1)
            self.assertEqual(bird.query(path, "SELECT 1", 1, 1)[1], [(1,)])
        ex = bird.dataset()[1]
        self.assertTrue(ex([(1,), (2,)], [(2,), (1,), (2,)]))
        self.assertFalse(ex([(1, 2)], [(2, 1)]))

    def test_reference_actions(self):
        for part in split("bfcl").values():
            for key in part:
                api = bfcl.BFCL(key)
                self.assertEqual(len(api.turns), len(api.expected))
                tools = {t.name for t in api.tools()}
                for turn, commands in enumerate(api.expected):
                    for command in commands:
                        self.assertIn(command.split("(")[0], tools)
                        api.responses.append(api.reference_call(api.world, command))
                    self.assertEqual(api.grade(turn, None), "", key)

    def test_simulator_isolation_and_missing_actions(self):
        task = bfcl.BFCL("multi_turn_base_152")
        other = bfcl.BFCL("multi_turn_base_152")
        task.world["TravelAPI"].credit_card_list.clear()
        self.assertNotEqual(
            task.world["TravelAPI"].credit_card_list,
            other.world["TravelAPI"].credit_card_list,
        )
        self.assertEqual(other.grade(0, "done"), "empty turn")
        task.responses.append("done")
        self.assertIn("state mismatch", task.grade(0, "done"))
        with self.assertRaises(ValueError):
            task.reference_call(task.world, "lookup(dynamic_value())")
        with self.assertRaises(ValueError):
            task.reference_call(task.world, "book_flight(dynamic_value())")
        self.assertEqual(set(task.public(0)), {"request"})
