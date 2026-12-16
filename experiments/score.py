"""Summarize a controls run locally. Keep questions, answers and raw traces private."""

import argparse
from collections import Counter
import hashlib
from pathlib import Path
from statistics import stdev

from rsi.__main__ import BENCHES, fingerprint, open_frozen
from rsi.benchmarks import ROOT
from rsi.ledger import Ledger, QWEN
from rsi.loop import read, save, stats
from rsi.report import paired
from . import controls


def difference(before, after):
    rows = {
        key: (list(map(int, bits)), list(map(int, after[key])))
        for key, bits in before.items()
    }
    pairs = Counter(pair for row in rows.values() for pair in zip(*row, strict=True))
    return dict(**paired(rows), wins=pairs[0, 1], losses=pairs[1, 0])


def usage(ledger, name="", arm=None):
    """A reservation protects the cap. Only settled prices count as observed spend."""
    rows = [
        row
        for row in ledger.calls.values()
        if (not name or row["tag"].startswith(f"{name}/"))
        and (not arm or row["tag"].split("/")[2] == arm)
    ]
    return dict(
        calls=len(rows),
        unpriced=sum(not r["priced"] for r in rows),
        reserved=sum(r["cost"] for r in rows if not r["priced"]),
        cost=sum(r["cost"] for r in rows if r["priced"]),
        input=sum(r.get("input") or 0 for r in rows),
        output=sum(r.get("output") or 0 for r in rows),
    )


def arm_stats(folder, arm, cases, ledger):
    attempts = {
        (key, i): read(folder / str(i) / arm / f"{key}.json")
        for key in cases
        for i in (1, 2, 3)
    }
    bits = {
        key: "".join(str(int(attempts[key, i]["correct"])) for i in (1, 2, 3))
        for key in cases
    }
    scores = [sum(map(int, column)) for column in zip(*bits.values(), strict=True)]
    totals = stats(attempts)
    charges = usage(ledger, folder.name, arm)
    for key in ("calls", "input", "output", "cost"):
        expected = charges[key] + (charges["reserved"] if key == "cost" else 0)
        if abs(expected - totals[key]) > 1e-7:
            raise ValueError(f"Receipt mismatch for {folder.name} {arm} {key}")
    totals.update(charges)
    used, used_on_pass = Counter(), Counter()
    for row in attempts.values():
        called = {
            event["tool"]
            for turn in row["turns"]
            for event in turn["trace"]
            if event["type"] == "tool-call"
        }
        used.update(called)
        if row["correct"]:
            used_on_pass.update(called)
    return dict(
        **totals,
        scores=scores,
        accuracy=totals["solved"] / totals["tasks"],
        sd=stdev(scores) / len(cases),
        outcomes=bits,
        errors=Counter(
            next(t["error"] for t in row["turns"] if t["error"]).split(":")[0]
            for row in attempts.values()
            if not row["correct"]
        ),
        used=dict(sorted(used.items())),
        used_on_pass=dict(sorted(used_on_pass.items())),
    )


def summarize(folder, ledger):
    name = folder.name
    pkg = ROOT / "experiments" / name
    split = read(pkg / "split.json")
    frozen = open_frozen(pkg / "freeze.json", fingerprint(name, split))
    config = read(folder / "config.json")
    if config != dict(
        snapshot=read(pkg / "freeze.json")["sha256"],
        protocol=hashlib.sha256(Path(controls.__file__).read_bytes()).hexdigest(),
        arms=list(controls.arms_for(name, frozen)),
        prompt=controls.FORMAT[name],
    ):
        raise ValueError("Comparison protocol changed")
    results = {
        arm: arm_stats(folder, arm, split["test"], ledger) for arm in config["arms"]
    }
    end = "frozen" if "frozen" in results else "human"
    for arm, values in results.items():
        if arm != end:
            values["to_frozen"] = difference(
                values["outcomes"], results[end]["outcomes"]
            )
    totals = usage(ledger, name)
    for k in totals:
        if abs(totals[k] - sum(row[k] for row in results.values())) > 1e-7:
            raise ValueError(f"Receipt mismatch for {name} {k}")
    times = [read(folder / str(i) / "time.json") for i in (1, 2, 3)]
    return dict(
        config=config,
        results=results,
        **totals,
        **{key: sum(t[key] for t in times) for key in ("wall", "cpu")},
    )


def report(root):
    ledger = Ledger(root / "calls.jsonl", 6)
    try:
        if any(row["model"] != QWEN for row in ledger.calls.values()):
            raise ValueError("Control run must use only Qwen")
        benches = {
            b: summarize(root / b, ledger) for b in BENCHES if (root / b).is_dir()
        }
        total = usage(ledger)
        if not benches or sum(b["calls"] for b in benches.values()) != total["calls"]:
            raise ValueError("Missing benchmark or unexpected model calls")
        return dict(
            model=QWEN,
            total=total,
            benchmarks=benches,
            providers=Counter(
                x.get("provider") or "unknown" for x in ledger.calls.values()
            ),
        )
    finally:
        ledger.file.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    root = parser.parse_args().root
    data = report(root)
    save(root / "controls.json", data)
    for bench, result in data["benchmarks"].items():
        for arm, r in result["results"].items():
            print(
                f"{bench:6} {arm:11} {r['scores']}  {r['accuracy']:.1%} ± {r['sd']:.1%}  ${r['cost']:.4f}"
            )
    print(data["total"])
