"""BFCL v4 multi-turn base. Only local simulators. No evaluation of model-written Python."""

import ast
import importlib
import json
import sys
from copy import deepcopy
from functools import cache
from pathlib import Path
from pydantic_ai import Tool
from . import CACHE, asset, functions

REV = "6ea57973c7a6097fd7c5915698c54c17c5b1b6c8"
URL = f"https://raw.githubusercontent.com/ShishirPatil/gorilla/{REV}/berkeley-function-call-leaderboard/bfcl_eval"
APIS = {
    "TravelAPI": "travel_booking",
    "MessageAPI": "message_api",
    "TicketAPI": "ticket_api",
}


def schema(obj):
    if not isinstance(obj, dict):
        return obj
    result = {k: schema(v) for k, v in obj.items()}
    if result.get("type") in ("dict", "float"):
        result["type"] = {"dict": "object", "float": "number"}[result["type"]]
    return result


@cache
def dataset():
    base = CACHE / "bfcl_eval"
    hashes = json.loads(Path(__file__).with_name("bfcl_sha256.json").read_text())
    for rel, digest in hashes.items():
        asset(base / rel, f"{URL}/{rel}", digest)
    checker = functions(
        base / "eval_checker/multi_turn_eval/multi_turn_checker.py",
        "state_checker",
        "response_checker",
        "_compare_instances",
        "_is_subsequence_unordered",
    )
    data = base / "data"

    def records(path):
        return list(map(json.loads, path.read_bytes().splitlines()))

    name = "BFCL_v4_multi_turn_base.json"
    cases = {
        r["id"]: r
        for r in records(data / name)
        if set(r["involved_classes"]) <= APIS.keys()
    }
    truth = {
        r["id"]: r["ground_truth"] for r in records(data / "possible_answer" / name)
    }
    classes, docs = {}, {}
    sys.path.insert(0, str(CACHE))
    try:
        for api, file in APIS.items():
            module = importlib.import_module(
                "bfcl_eval.eval_checker.multi_turn_eval.func_source_code." + file
            )
            classes[api] = getattr(module, api)
            docs[api] = records(data / f"multi_turn_func_doc/{file}.json")
    finally:
        sys.path.pop(0)
    return cases, truth, classes, docs, checker


def invoke(method, *args, **kwargs):
    try:
        response = method(*args, **kwargs)
        return json.dumps(response) if isinstance(response, dict) else str(response)
    except Exception as exc:
        return f"Error during execution: {exc}"


class BFCL:
    output = str
    prompt = (
        "Use the supplied simulated APIs to fulfill each user request. Preserve state across "
        "turns, check tool results and reply briefly after completing the requested actions."
    )

    def __init__(self, case):
        cases, answers, classes, self.docs, self.checker = dataset()
        entry = cases[case]
        self.turns = [turn[0]["content"] for turn in entry["question"]]
        self.expected = answers[case]
        self.world = {}
        for name in entry["involved_classes"]:
            obj = classes[name]()
            obj._load_scenario(
                deepcopy(entry["initial_config"].get(name, {})), long_context=False
            )
            self.world[name] = obj
        self.oracle = deepcopy(self.world)
        self.responses = []
        self.previous = 0

    def public(self, n):
        return {"request": self.turns[n]}

    def bind(self, obj, doc):
        method = getattr(obj, doc["name"])

        def call(**kwargs):
            output = invoke(method, **kwargs)
            self.responses.append(output)
            return output

        return Tool.from_schema(
            call,
            name=doc["name"],
            description=doc["description"],
            json_schema=schema(doc["parameters"]),
            sequential=True,
        )

    def tools(self):
        return [
            self.bind(obj, doc)
            for name, obj in self.world.items()
            for doc in self.docs[name]
        ]

    def reference_call(self, world, text):
        # Pinned reference calls contain literals only. Model arguments use bind() above.
        expr = ast.parse(text, mode="eval").body
        if (
            not isinstance(expr, ast.Call)
            or not isinstance(expr.func, ast.Name)
            or expr.func.id.startswith("_")
        ):
            raise ValueError("Invalid reference call")
        method = next(
            (
                getattr(obj, expr.func.id)
                for obj in world.values()
                if hasattr(obj, expr.func.id)
            ),
            None,
        )
        if method is None:
            raise ValueError("Unknown reference method")
        return invoke(
            method,
            *map(ast.literal_eval, expr.args),
            **{k.arg: ast.literal_eval(k.value) for k in expr.keywords},
        )

    def grade(self, n, answer):
        reference = [
            self.reference_call(self.oracle, call) for call in self.expected[n]
        ]
        used = len(self.responses) - self.previous
        self.previous = len(self.responses)
        if not reference:
            return ""
        if not used:
            return "empty turn"
        state = self.checker["state_checker"](self.world, self.oracle)
        if not state["valid"]:
            return "state mismatch: " + ", ".join(state["details"]["differences"])
        response = self.checker["response_checker"](self.responses, reference, n)
        return "" if response["valid"] else "missing response"
