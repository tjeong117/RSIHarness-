"""Replay the frozen tasks with simpler Qwen baselines. No learning or selection."""

import argparse
import asyncio
import hashlib
from pathlib import Path
import time

from pydantic_ai import Tool
from pydantic_ai.exceptions import ModelAPIError

from rsi.__main__ import BENCHES, check, fingerprint, open_frozen
from rsi.artifacts import Harness, Program
from rsi.benchmarks import ROOT
from rsi.executor import attempt
from rsi.ledger import BudgetReached, Ledger, models
from rsi.loop import read, save

FORMAT = {
    "jugs": "Submit the complete move list.",
    "dyck": "Submit only the missing closing brackets separated by single spaces.",
    "bird": "Submit one SQLite query for the question and evidence.",
    "bfcl": "Complete the user's requests in the simulated environment.",
}


def arms_for(name, frozen):
    regular = Harness(prompt=FORMAT[name])
    arms = {"regular": regular}
    if name != "bfcl":  # The simulator APIs are required for any actions.
        arms["minimal"] = regular
    if name in ("jugs", "dyck"):
        arms["javascript"] = regular
    arms["human"] = Harness(**frozen["baseline"])
    if frozen["selected"] != frozen["baseline"]:
        arms["frozen"] = Harness(**frozen["selected"])
    return arms


def javascript(public):
    """Let Qwen write disposable code, using the same worker as GLM's helpers."""
    description = (
        "Run a JavaScript function body you write. The public task is already available "
        f"as input with fields {', '.join(public)}. Return a JSON value using return. "
        "No imports or I/O. Each call starts fresh."
    )

    def run_javascript(code: str) -> str:
        try:
            return Program(
                name="run_javascript", description=description, code=code
            ).run(public)
        except ValueError as exc:
            return f"Tool error: {exc}"[:350]

    return Tool(run_javascript, description=description)


class ControlTask:
    """Change the optional tools only. Keep the native inputs, submission and verifier."""

    def __init__(self, task, arm):
        self.turns, self.output = task.turns, task.output
        self.public, self.grade = task.public, task.grade
        self.task, self.arm = task, arm

    def tools(self):
        native = self.task.tools()
        if self.arm == "minimal":
            return [
                t for t in native if getattr(t, "__name__", "") == "describe_schema"
            ]
        if self.arm == "javascript":
            return [*native, javascript(self.public(0))]
        return native


async def run_bench(name, out, qwen, ledger):
    package = ROOT / "experiments" / name
    split = read(package / "split.json")
    frozen = open_frozen(package / "freeze.json", fingerprint(name, split))
    cases, arms = split["test"], arms_for(name, frozen)
    folder = out / name
    check(
        folder / "config.json",
        dict(
            snapshot=read(package / "freeze.json")["sha256"],
            protocol=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            arms=list(arms),
            prompt=FORMAT[name],
        ),
    )
    slots = asyncio.Semaphore(8)

    async def one(i, key, repeat):
        async with slots:
            # Rotate the first arm across questions and repeats to spread ordering effects.
            order = list(arms)
            offset = (i + repeat - 1) % len(arms)
            for arm in order[offset:] + order[:offset]:
                tag = f"{name}/{repeat}/{arm}/{key}/"
                path = folder / str(repeat) / arm / f"{key}.json"
                if not path.exists():
                    task = ControlTask(BENCHES[name](cases[key]), arm)
                    save(path, await attempt(qwen, ledger, tag, task, arms[arm]))

    for repeat in (1, 2, 3):
        part = folder / str(repeat)
        started, cpu = time.monotonic(), time.process_time()
        async with asyncio.TaskGroup() as group:
            for i, key in enumerate(cases):
                group.create_task(one(i, key, repeat))
        if not (part / "time.json").exists():
            save(
                part / "time.json",
                dict(wall=time.monotonic() - started, cpu=time.process_time() - cpu),
            )
        scores = {
            a: sum(read(part / a / f"{k}.json")["correct"] for k in cases) for a in arms
        }
        print(name, repeat, scores, "/", len(cases), ledger.total(), flush=True)


async def run(out, budget, bench):
    out.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(out / "calls.jsonl", budget)
    try:
        async with models(ledger, False) as (qwen, _):
            for name in [bench] if bench else ("jugs", "dyck", "bfcl", "bird"):
                await run_bench(name, out, qwen, ledger)
    finally:
        ledger.file.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bench", nargs="?", choices=BENCHES)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--budget", type=float, default=5)
    try:
        asyncio.run(run(**vars(parser.parse_args())))
    except* (BudgetReached, ModelAPIError) as errors:
        print("Stopped. Completed attempts saved.", type(errors.exceptions[0]).__name__)
        raise SystemExit(2)
