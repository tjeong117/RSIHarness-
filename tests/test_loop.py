"""Exercise the same Pydantic AI agents as live runs, with in-memory model responses."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pydantic import BaseModel
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from rsi.artifacts import Change, Harness, Program
from rsi.diagnostics import changed_fields, recorded
from rsi.executor import attempt
from rsi.ledger import Ledger
from rsi.loop import Study, compare
from rsi.glm_tools import Proposal, development_tools, preview
from rsi.reviewer import INSTRUCTIONS, regressions


class Answer(BaseModel):
    text: str


class Fixture:
    prompt = "Return the shorter label."
    output = Answer

    def __init__(self, key):
        self.turns = [key]

    def public(self, n):
        return {"question": self.turns[n]}

    def tools(self):
        return []

    def grade(self, n, answer):
        return "" if answer.text == "yes" else "incorrect"


def reply(tool_name, **kwargs):
    return ModelResponse(parts=[ToolCallPart(tool_name, kwargs)])


class LoopTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ledger = Ledger(self.root / "ledger", 1)
        self.addCleanup(self.ledger.file.close)

    async def test_reviewer_tool_window_and_submission(self):
        requests = []

        def glm(messages, info):
            self.assertEqual(info.instructions, INSTRUCTIONS.rstrip())
            self.assertEqual([t.name for t in info.output_tools], ["propose"])
            requests.append([t.name for t in info.function_tools])
            if len(requests) == 1:
                return reply("inspect_trace", task_id="dev")
            response = json.loads(messages[-1].parts[0].content)
            if len(requests) == 2:
                self.assertEqual(response["error"], "incorrect")
                return reply("try_tool", task_id="dev", code='return {text:"yes"};')
            self.assertEqual(response["verdict"], "pass")
            return reply(
                "propose",
                kind="stop",
                evidence=["dev"],
                hypothesis="The preview alone cannot justify changing the harness.",
            )

        qwen = FunctionModel(lambda messages, info: reply("submit", text="no"))
        study = Study(self.root, "mock", Fixture, qwen, self.ledger)
        result = await study.learn({"dev": "public"}, FunctionModel(glm))
        tools = ["inspect_trace", "try_tool"]
        self.assertEqual(requests, [tools, tools, []])
        self.assertEqual(result["selected"], result["baseline"])

    async def test_learning_rejection_resume_and_frozen_isolation(self):
        decisions = []
        seen = []

        def glm(messages, info):
            packet = json.loads(messages[0].parts[0].content)
            self.assertNotIn("unseen", str(packet))
            decisions.append(packet)
            memory = ["help first", "help second", "help both"][len(decisions) - 1]
            return reply(
                "propose",
                kind="memory",
                content=memory,
                evidence=["a", "b"],
                hypothesis="A short procedural cue should help answer more cases.",
            )

        def qwen(messages, info):
            key = messages[0].parts[0].content
            seen.append(key)
            self.assertNotIn("hypothesis", info.instructions)
            ok = (
                "help both" in info.instructions
                or ("help first" in info.instructions and key == "first")
                or ("help second" in info.instructions and key == "second")
            )
            return reply("submit", text="yes" if ok else "no")

        s = Study(self.root, "mock", Fixture, FunctionModel(qwen), self.ledger)
        plan = {"a": "first", "b": "second"}
        frozen = await s.learn(plan, FunctionModel(glm))
        self.assertEqual([d["incumbent"] for d in decisions], [0, 1, 1])
        self.assertEqual(decisions[2]["lessons"][1]["losses"], ["a"])
        self.assertNotIn("last_regressions", decisions[1])
        lost = decisions[2]["last_regressions"]["a"]
        self.assertEqual((lost["round"], lost["turn"]), (2, 0))
        self.assertNotEqual(lost["passing"]["calls"], lost["failing"]["calls"])
        self.assertEqual(frozen["round"], 3)
        self.assertEqual(frozen["stop"], "solved development")
        self.assertEqual(len(seen), 8)
        self.assertEqual(frozen, await s.learn(plan, None))
        self.assertEqual(len(seen), 8)
        trials = await s.evaluate({"unseen": "unseen"}, frozen)
        self.assertEqual(len(decisions), 3)
        self.assertEqual(seen.count("unseen"), 6)
        self.assertTrue(all(t["gains"] == ["unseen"] for t in trials))

    async def test_bad_output_is_a_failure(self):
        def bad(messages, info):
            return reply("submit", missing="wrong")

        row = await attempt(
            FunctionModel(bad),
            self.ledger,
            "x",
            Fixture("a"),
            Harness(prompt=Fixture.prompt),
        )
        self.assertFalse(row["correct"])
        self.assertTrue(row["turns"][0]["error"])

    async def test_workflow_review(self):
        def model(messages, info):
            return reply("submit", text="yes" if len(messages) > 1 else "no")

        row = await attempt(
            FunctionModel(model),
            self.ledger,
            "x",
            Fixture("a"),
            Harness(prompt=Fixture.prompt, workflow="review"),
        )
        self.assertTrue(row["correct"])
        self.assertEqual(
            sum(x["type"] == "tool-call" for x in row["turns"][0]["trace"]), 2
        )

    async def test_bad_review_preserves_incumbent(self):
        def bad(messages, info):
            return reply("submit", text="no")

        s = Study(self.root, "mock", Fixture, FunctionModel(bad), self.ledger)
        with patch("rsi.loop.review", side_effect=TimeoutError):
            frozen = await s.learn({"a": "first"}, None)
        self.assertEqual(frozen["round"], 0)
        self.assertEqual(frozen["selected"], frozen["baseline"])
        self.assertIn("review failed", frozen["stop"])

    async def test_fresh_helper_reaches_qwen_without_verdict(self):
        code = "return {answer: input.question.toLowerCase()};"

        def glm(messages, info):
            packet = json.loads(messages[0].parts[0].content)
            self.assertIn("text", packet["submission_schema"]["properties"])
            return reply(
                "propose",
                kind="tool",
                name="lowercase",
                content=code,
                description="Convert input to lowercase.",
                prefetch_tool=True,
                evidence=["case"],
                hypothesis="Normalize the casing before the first request.",
            )

        def qwen(messages, info):
            self.assertNotIn("verdict", info.instructions)
            if "Prefetched tool output" in info.instructions:
                self.assertIn("lowercase", [t.name for t in info.function_tools])
                self.assertIn('{"answer":"yes"}', info.instructions)
                return reply("submit", text="yes")
            return reply("submit", text="YES")

        s = Study(self.root, "mock", Fixture, FunctionModel(qwen), self.ledger)
        frozen = await s.learn({"case": "YES"}, FunctionModel(glm))
        self.assertEqual(frozen["round"], 1)
        self.assertEqual(frozen["selected"]["workflow"], "prefetch")
        self.assertEqual(frozen["selected"]["program"]["code"], code)

    async def test_timeout_is_a_failed_attempt(self):
        def slow(messages, info):
            raise TimeoutError()

        row = await attempt(
            FunctionModel(slow),
            self.ledger,
            "local",
            Fixture("one"),
            Harness(prompt=Fixture.prompt),
        )
        self.assertFalse(row["correct"])
        self.assertEqual(row["turns"][0]["error"], "TimeoutError")

    def test_guard(self):
        with self.assertRaises(ValueError):
            compare({"a": {}}, {})

        def rows(seq):
            return {i: dict(correct=x) for i, x in enumerate(seq)}

        self.assertFalse(compare(rows([1, 0, 0]), rows([0, 1, 1]))["accept"])
        self.assertFalse(compare(rows([1]), rows([1]))["accept"])


class EditTest(unittest.TestCase):
    def test_regression_compares_the_same_turn_and_keeps_previous_observation(self):
        def row(value, error):
            first = dict(error="", trace=[dict(type="tool-return", value="known")])
            call = dict(type="tool-call", tool="act", value=value)
            second = dict(error=error, trace=[call], question="go", answer="")
            return dict(correct=not error, calls=2, turns=[first, second])

        good = row("known", "")
        good["turns"].append(dict(error="", trace=[]))
        bad = row("guessed", "state mismatch")
        pair = regressions(
            {0: {"a": good}, 1: {"a": bad}}, dict(parent=0, round=1, losses=["a"])
        )["a"]
        self.assertEqual(pair["turn"], 1)
        self.assertEqual(pair["passing"]["calls"], [["act", "known"]])
        self.assertEqual(pair["failing"]["previous_result"], "known")
        self.assertEqual(pair["failing"]["calls"], [["act", "guessed"]])

    def test_diagnostics_only_report_public_paths(self):
        before = {"account123": [{"title": "submitted"}]}
        after = {"account123": [{"title": "expected", "hidden": "private"}]}
        fields = list(changed_fields(before, after, "records", {"title"}))
        self.assertEqual(fields, ["records.*[0].keys", "records.*[0].title"])
        self.assertEqual(list(changed_fields([], [42], "rows", set())), ["rows.length"])
        with self.assertRaises(ValueError):
            recorded({"trace": [{"type": "retry-prompt"}]})

    def test_reviewer_can_only_read_supplied_development_cases(self):
        inspect, attempt_tool = development_tools(
            {"dev": Fixture("public")}, {0: {}}, 0, []
        )
        self.assertEqual(inspect("held_out"), "Unknown development trace.")
        self.assertEqual(
            attempt_tool("held_out", "return input;"), "Unknown development ID."
        )

    def test_recombine_only_rejected_independent_edits(self):
        data = dict(
            evidence=["one"],
            hypothesis="Two different fixes may complement each other.",
        )
        memory = Proposal(kind="memory", content="remember", **data)
        prompt = Proposal(kind="prompt", content="Use a short label.", **data)
        lessons = [
            dict(round=i, edit=e.model_dump(), accept=False)
            for i, e in enumerate((memory, prompt), start=1)
        ]
        initial = Harness(prompt=Fixture.prompt)

        def apply(rounds):
            proposal = Proposal(kind="combine", rounds=rounds, **data)
            return proposal.apply(initial, {"one": {}}, [], lessons)

        candidate = apply([1, 2])
        self.assertEqual(candidate.memory, memory.content)
        self.assertEqual(candidate.prompt, prompt.content)
        self.assertEqual(initial.memory, "")
        for invalid in ([1, 9], [1, 1]):
            with self.assertRaises(ValueError):
                apply(invalid)
        lessons[0]["accept"] = True
        with self.assertRaises(ValueError):
            apply([1, 2])

    def test_preview_distinguishes_unknown_wrong_and_verified(self):
        task = Fixture("public")
        for code, outcome in [
            ('return {answer: "no"};', "incorrect"),
            ('return {text: "yes"};', "pass"),
            ('return {notes: "yes"};', "helper output only, not a complete submission"),
        ]:
            self.assertEqual(preview(task, code, "")["verdict"], outcome)
        with self.assertRaises(ValueError):
            Proposal(
                kind="memory",
                evidence=["a"],
                prefetch_tool=True,
                hypothesis="A reusable reminder should reduce mistakes.",
                content="Keep names short",
            ).apply(Harness(prompt=Fixture.prompt), {"a": {}}, [])

    def apply(self, kind, body, **extra):
        return Change(
            kind=kind,
            content=body,
            hypothesis="Shorten the plan to avoid token exhaustion.",
            evidence=["one"],
            **extra,
        ).apply(Harness(prompt=Fixture.prompt), {"one": {"amount": 1}}, ["sim"])

    def test_edit_scope(self):
        for kind in ["budget", "grader", "unknown"]:
            with self.assertRaises(ValueError):
                self.apply(kind, "change")
        with self.assertRaises(ValueError):
            self.apply("tool", "return 1;", name="sim", description="Should collide")
        with self.assertRaises(ValueError):
            self.apply("workflow", "prefetch")
        with self.assertRaises(ValueError):
            self.apply("prompt", "")
        new = self.apply("skill", "Use the unit price", triggers=["price"])
        self.assertIn("unit price", new.instructions("Price of a book"))
        self.assertNotIn("unit price", new.instructions("Find the book"))

    def test_program(self):
        candidate = self.apply(
            "tool",
            "return input.amount + Number(data);",
            name="add_delta",
            description="Add a numeric delta",
            example_data="1",
        )
        self.assertEqual(candidate.program.run({"amount": 2}, "3"), "5")
        for code in ["while(true){}", "return process.env", "return 'x'.repeat(6000)"]:
            with self.assertRaises(ValueError):
                Program(name="test", description="Failure test", code=code).run({})
