"""Run development, evaluate a saved snapshot or replay the packaged comparison."""

import argparse
import asyncio
import hashlib
import json
import sqlite3
import time
from importlib.metadata import version
from pathlib import Path
from pydantic_ai.exceptions import ModelAPIError
from .benchmarks import ROOT
from .benchmarks.bfcl import BFCL
from .benchmarks.bird import Bird
from .benchmarks.dyck import Dyck
from .benchmarks.heldout import fresh_cases
from .benchmarks.jugs import Jugs
from .ledger import BudgetReached, Ledger, models, QWEN, GLM, SETTINGS, ENDPOINT
from .loop import Study, read, save
from .report import summary

BENCHES = {"jugs": Jugs, "bird": Bird, "bfcl": BFCL, "dyck": Dyck}
SOURCE = Path(__file__).parent


def fingerprint(bench, split):
    files = [
        "executor.py",
        "artifacts.py",
        "worker.py",
        "benchmarks/__init__.py",
        f"benchmarks/{bench}.py",
    ]
    if bench == "bfcl":
        files.append("benchmarks/bfcl_sha256.json")
    return dict(
        bench=bench,
        model=QWEN,
        endpoint=ENDPOINT,
        settings=SETTINGS,
        sqlite=sqlite3.sqlite_version,
        packages={
            name: version(name) for name in ("pydantic-ai-slim", "quickjs", "openai")
        },
        source={
            f: hashlib.sha256((SOURCE / f).read_bytes()).hexdigest() for f in files
        },
        split=hashlib.sha256(json.dumps(split).encode()).hexdigest(),
    )


def check(path, config):
    if path.exists() and read(path) != config:
        raise ValueError(
            f"Configuration mismatch at {path}. Use a fresh output directory."
        )
    save(path, config)


def seal(snapshot):
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


def open_frozen(path, expected):
    snapshot = read(path)
    checksum = snapshot.pop("sha256")
    if checksum != seal(snapshot) or snapshot["runtime"] != expected:
        raise ValueError(
            "Frozen artifacts, evaluation sources, versions or split changed"
        )
    return snapshot


async def run(action, bench, out, budget, rounds, cases=None):
    if cases and (action != "replay" or not bench):
        raise ValueError("--cases requires replay and one benchmark")
    out.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(out / "calls.jsonl", budget)
    try:
        async with models(ledger, action == "learn") as (qwen, glm):
            for name in [bench] if bench else BENCHES:
                folder = out / name
                package = ROOT / "experiments" / name
                split = read(package / "split.json")
                if set(split["dev"]) & set(split["test"]):
                    raise ValueError("Split overlaps")
                info = fingerprint(name, split)
                study = Study(folder, name, BENCHES[name], qwen, ledger)
                freeze = folder / "freeze.json"
                started, cpu = time.monotonic(), time.process_time()
                if action == "learn":
                    check(
                        folder / "config.json",
                        dict(
                            runtime=info,
                            reviewer=GLM,
                            rounds=rounds,
                            reviewer_source={
                                f: hashlib.sha256((SOURCE / f).read_bytes()).hexdigest()
                                for f in [
                                    "reviewer.py",
                                    "diagnostics.py",
                                    "glm_tools.py",
                                    "glm.md",
                                    "loop.py",
                                ]
                            },
                        ),
                    )
                    if freeze.exists():
                        continue
                    result = await study.learn(split["dev"], glm, rounds)
                    snapshot = dict(runtime=info, **result)
                    save(freeze, dict(sha256=seal(snapshot), **snapshot))
                    print(
                        name,
                        "frozen round",
                        result["round"],
                        result["stop"],
                        flush=True,
                    )
                else:
                    frozen = open_frozen(
                        (package if action == "replay" else folder) / "freeze.json",
                        info,
                    )
                    if cases:
                        extra = fresh_cases(name, cases, split)
                        split = {"dev": split["dev"], "test": extra}
                        frozen = dict(frozen, additional_cases=extra)
                    check(folder / "evaluated.json", frozen)
                    if (folder / "test-stats.json").exists():
                        summary(folder, split)
                        continue
                    await study.evaluate(split["test"], frozen)
                phase = "dev" if action == "learn" else "test"
                save(
                    folder / f"{phase}-stats.json",
                    dict(
                        wall=time.monotonic() - started,
                        cpu=time.process_time() - cpu,
                        **ledger.total(f"{name}/{phase}/"),
                    ),
                )
                if phase == "test":
                    summary(folder, split)
                print("Study spend", ledger.total(), flush=True)
    finally:
        ledger.file.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m rsi", description=__doc__)
    parser.add_argument("action", choices=["learn", "evaluate", "replay"])
    parser.add_argument("bench", nargs="?", choices=list(BENCHES))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--cases", type=Path, help="JSON list of fresh cases for one frozen replay"
    )
    parser.add_argument("--budget", type=float, default=6)
    parser.add_argument("--rounds", type=int, choices=range(1, 7), default=4)
    try:
        asyncio.run(run(**vars(parser.parse_args())))
    except* BudgetReached:
        print("Stopped at the shared spending cap. All completed tasks are saved.")
        raise SystemExit(2)
    except* ModelAPIError:
        print(
            "Model API unavailable. Check access and retry the same command to resume."
        )
        raise SystemExit(3)
