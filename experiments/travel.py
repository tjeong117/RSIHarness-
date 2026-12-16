"""Replay the travel study. Rejected configurations are for measurement only."""

import argparse
import asyncio
from pathlib import Path
import time

from rsi.__main__ import check, fingerprint, open_frozen, seal
from rsi.artifacts import Harness
from rsi.benchmarks import ROOT
from rsi.benchmarks.bfcl import BFCL
from rsi.benchmarks.heldout import fresh_cases
from rsi.ledger import Ledger, models
from rsi.loop import Study, read, save
from .controls import arms_for
from .score import arm_stats, usage

PACKAGE = ROOT / "experiments/bfcl"


def configurations(record):
    plan = record["plan"]
    if seal(plan) != record["sha256"]:
        raise ValueError("Travel comparison plan changed")
    split = read(PACKAGE / "split.json")
    path = PACKAGE / "freeze.json"
    original = open_frozen(path, fingerprint("bfcl", split))
    if read(path)["sha256"] != plan["original"]:
        raise ValueError("Original travel snapshot changed")
    arms = arms_for("bfcl", original)
    aliases = {}
    for name, run in plan["reviewers"].items():
        harness = Harness(**run["selected"])
        same = next((key for key, value in arms.items() if value == harness), None)
        if same:
            aliases[name] = same
        else:
            arms[name] = harness
    for name, example in plan["rejected"].items():
        arms[name] = Harness(**example)
    return split, arms, aliases


async def run(out, budget):
    record = read(PACKAGE / "review.json")
    split, arms, aliases = configurations(record)
    out.mkdir(parents=True, exist_ok=True)
    check(
        out / "manifest.json",
        dict(
            plan=record["sha256"],
            aliases=aliases,
            arms={k: v.model_dump() for k, v in arms.items()},
        ),
    )
    check(out / "cases.json", record["plan"]["cases"])
    fresh = fresh_cases("bfcl", out / "cases.json", split)
    cases = {key: key for key in fresh.values()}
    ledger = Ledger(out / "calls.jsonl", budget)
    folder = out / "bfcl"
    try:
        async with models(ledger, False) as (qwen, _):
            study = Study(folder, "bfcl", BFCL, qwen, ledger)
            order = list(arms)
            for repeat in (1, 2, 3):
                # Rotate between repeats. Study.batch reverses alternating case orders.
                phase = str(repeat)
                clock = folder / phase / "time.json"
                if not clock.exists():
                    start, cpu = time.monotonic(), time.process_time()
                    await study.batch(phase, cases, {a: arms[a] for a in order}, repeat)
                    save(
                        clock,
                        dict(
                            wall=time.monotonic() - start, cpu=time.process_time() - cpu
                        ),
                    )
                order = order[1:] + order[:1]
        rows = {arm: arm_stats(folder, arm, cases, ledger) for arm in arms}
        times = [read(folder / str(i) / "time.json") for i in (1, 2, 3)]
        report = dict(
            plan=record["sha256"],
            results=rows,
            aliases=aliases,
            total=usage(ledger),
            times=times,
        )
        save(out / "report.json", report)
        print(report["total"])
    finally:
        ledger.file.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--budget", type=float, required=True)
    asyncio.run(run(**vars(parser.parse_args())))
