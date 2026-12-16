"""Follow-up to the optional JavaScript control. Change only the tool-use instruction."""

import argparse
import asyncio
from collections import Counter
import hashlib
from pathlib import Path
import time

from rsi.__main__ import BENCHES, check, fingerprint, open_frozen
from rsi.artifacts import Harness
from rsi.benchmarks import ROOT
from rsi.ledger import Ledger, QWEN, models
from rsi.loop import Study, read, save
from . import controls
from .score import arm_stats, usage

GUIDANCE = "Use run_javascript to compute your answer before submitting. Write the code yourself using the input fields in the tool description."


async def run(out, budget):
    out.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(out / "calls.jsonl", budget)
    results = {}
    try:
        async with models(ledger, False) as (qwen, _):
            for name in ("jugs", "dyck"):
                pkg, folder = ROOT / "experiments" / name, out / name
                split = read(pkg / "split.json")
                open_frozen(pkg / "freeze.json", fingerprint(name, split))
                prompt = controls.FORMAT[name] + " " + GUIDANCE
                config = dict(
                    snapshot=read(pkg / "freeze.json")["sha256"],
                    protocol=hashlib.sha256(
                        Path(controls.__file__).read_bytes()
                    ).hexdigest(),
                    prompt=prompt,
                )
                check(folder / "config.json", config)

                def task(case, cls=BENCHES[name]):
                    return controls.ControlTask(cls(case), "javascript")

                study = Study(folder, name, task, qwen, ledger)
                started, cpu = time.monotonic(), time.process_time()
                for repeat in (1, 2, 3):
                    await study.batch(
                        str(repeat), split["test"], {"guided": Harness(prompt=prompt)}
                    )
                if not (folder / "time.json").exists():
                    save(
                        folder / "time.json",
                        dict(
                            wall=time.monotonic() - started,
                            cpu=time.process_time() - cpu,
                        ),
                    )
                row = arm_stats(folder, "guided", split["test"], ledger)
                results[name] = dict(config=config, **row, **read(folder / "time.json"))
                print(name, row["scores"], row["used"], usage(ledger), flush=True)
        if any(row["model"] != QWEN for row in ledger.calls.values()):
            raise ValueError("The JavaScript control must use only Qwen")
        providers = Counter(
            row.get("provider") or "unknown" for row in ledger.calls.values()
        )
        save(
            out / "guided.json",
            dict(
                model=QWEN,
                total=usage(ledger),
                benchmarks=results,
                providers=providers,
            ),
        )
    finally:
        ledger.file.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--budget", type=float, default=1)
    asyncio.run(run(**vars(parser.parse_args())))
