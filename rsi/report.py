"""Make a portable report from the per-task receipts. No prompts, secrets or reference answers."""

from collections import Counter
from random import Random
from statistics import mean, stdev
from .loop import read, save, stats


def paired(rows):
    # A question, including all of its repeats, is the sampling unit.
    diffs = [sum(b) - sum(a) for a, b in rows.values()]
    attempts = sum(len(a) for a, _ in rows.values())
    random = Random(42)
    draws = sorted(
        sum(random.choices(diffs, k=len(diffs))) / attempts for _ in range(10000)
    )
    return dict(
        delta=sum(diffs) / attempts,
        interval=[draws[249], draws[9749]],
        up=sum(v > 0 for v in diffs),
        down=sum(v < 0 for v in diffs),
    )


def summary(folder, split):
    frozen = read(folder / "evaluated.json")
    changed = frozen["baseline"] != frozen["selected"]
    arms = ["baseline", "selected"] if changed else ["baseline"]
    totals, series = {}, {}
    outcomes = {key: [[], []] for key in split["test"]}
    for i, arm in enumerate(arms):
        series[arm] = []
        combined = {}
        for n in (1, 2, 3):
            for key in outcomes:
                row = read(folder / f"test/{n}/{arm}/{key}.json")
                outcomes[key][i].append(int(row["correct"]))
                combined[n, key] = row
            series[arm].append(sum(pair[i][-1] for pair in outcomes.values()))
        totals[arm] = dict(
            **stats(combined),
            scores=series[arm],
            accuracy=mean(series[arm]) / len(outcomes),
            sd=stdev(series[arm]) / len(outcomes),
            failures=Counter(
                next(t["error"] for t in row["turns"] if t["error"])
                for row in combined.values()
                if not row["correct"]
            ),
            used=Counter(
                name
                for row in combined.values()
                for name in {
                    x["tool"]
                    for t in row["turns"]
                    for x in t["trace"]
                    if x["type"] == "tool-call"
                }
            ),
        )
    trials = read(folder / "trials.json")
    test = read(folder / "test-stats.json")
    for key in ("cost", "calls", "input", "output"):
        if abs(test[key] - sum(a[key] for a in totals.values())) > 1e-7:
            raise ValueError(f"Test ledger mismatch: {key}")
    result = dict(
        totals=totals,
        test=test,
        paired=paired(outcomes) if changed else None,
        gains=sum(len(t["gains"]) for t in trials),
        losses=sum(len(t["losses"]) for t in trials),
        outcomes={k: pair[: len(arms)] for k, pair in outcomes.items()},
    )
    save(folder / "report.json", result)
    for arm, v in totals.items():
        print(
            f"{arm:9} {v['scores']} / {len(outcomes)}  {v['accuracy']:.1%} ± {v['sd']:.1%}  "
            f"{v['input'] + v['output']:,} tokens  ${v['cost']:.4f}"
        )
    print(
        f"Paired change: {result['paired']['delta']:+.1%}"
        if changed
        else "No change promoted. One shared reference."
    )
    return result
