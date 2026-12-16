"""One decision per development batch. Frozen evaluation has no reviewer."""

import asyncio
import json
from pydantic_ai.exceptions import UsageLimitExceeded, UnexpectedModelBehavior
from .artifacts import Harness
from .executor import attempt
from .glm_tools import Proposal
from .reviewer import review


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    temp.replace(path)


def read(path):
    return json.loads(path.read_text())


def compare(before, after):
    if not before or before.keys() != after.keys():
        raise ValueError("Only compare complete matched batches")
    gains = [k for k in before if after[k]["correct"] and not before[k]["correct"]]
    losses = [k for k in before if before[k]["correct"] and not after[k]["correct"]]
    return dict(gains=gains, losses=losses, accept=bool(gains and not losses))


def stats(rows):
    return dict(
        solved=sum(x["correct"] for x in rows.values()),
        tasks=len(rows),
        **{
            k: sum(x[k] for x in rows.values())
            for k in ("input", "output", "cost", "seconds", "calls")
        },
    )


class Study:
    def __init__(self, path, bench, world, qwen, ledger, concurrency=8):
        self.path, self.bench, self.world, self.qwen, self.ledger = (
            path,
            bench,
            world,
            qwen,
            ledger,
        )
        self.slots = asyncio.Semaphore(concurrency)

    async def batch(self, phase, cases, arms, repeat=0):
        folder = self.path / phase

        async def one(i, key):
            async with self.slots:
                order = list(arms)
                if (i + repeat) % 2:
                    order.reverse()
                for arm in order:
                    file = folder / arm / f"{key}.json"
                    if file.exists():
                        continue
                    tag = f"{self.bench}/{phase}/{arm}/{key}/"
                    result = await attempt(
                        self.qwen, self.ledger, tag, self.world(cases[key]), arms[arm]
                    )
                    save(file, result)

        async with asyncio.TaskGroup() as group:
            for i, k in enumerate(cases):
                group.create_task(one(i, k))
        batches = {a: {k: read(folder / a / f"{k}.json") for k in cases} for a in arms}
        print(
            self.bench,
            phase,
            {a: stats(r)["solved"] for a, r in batches.items()},
            "/",
            len(cases),
            flush=True,
        )
        return batches

    async def learn(self, cases, glm, limit=4):
        base = incumbent = Harness(prompt=self.world.prompt)
        batches = {0: (await self.batch("dev/0", cases, {"qwen": base}))["qwen"]}
        parent, stale, lessons = 0, 0, []
        worlds = {k: self.world(v) for k, v in cases.items()}
        stop = "round limit"
        for n in range(1, limit + 1):
            if all(x["correct"] for x in batches[parent].values()):
                stop = "solved development"
                break
            proposal = self.path / f"dev/{n}/change.json"
            if proposal.exists():
                cached = read(proposal)
                edit, candidate = (
                    Proposal(**cached["edit"]),
                    Harness(**cached["candidate"]),
                )
            else:
                events = []
                try:
                    edit, candidate = await review(
                        glm,
                        f"{self.bench}/dev/{n}/glm/",
                        incumbent,
                        worlds,
                        batches,
                        parent,
                        lessons,
                        events,
                    )
                except (
                    UnexpectedModelBehavior,
                    UsageLimitExceeded,
                    TimeoutError,
                ) as exc:
                    stop = "review failed: " + type(exc).__name__
                    save(proposal.parent / "error.json", dict(reason=str(exc)[:500]))
                    break
                finally:
                    save(proposal.parent / "review.json", events)
                save(
                    proposal,
                    dict(edit=edit.model_dump(), candidate=candidate.model_dump()),
                )
            if edit.kind == "stop":
                stop = edit.hypothesis
                break
            batches[n] = (await self.batch(f"dev/{n}", cases, {"qwen": candidate}))[
                "qwen"
            ]
            result = compare(batches[parent], batches[n])
            lessons.append(
                dict(
                    round=n,
                    parent=parent,
                    edit=edit.model_dump(),
                    **result,
                    before=stats(batches[parent]),
                    after=stats(batches[n]),
                )
            )
            save(self.path / "lessons.json", lessons)
            if result["accept"]:
                incumbent, parent, stale = candidate, n, 0
            else:
                stale += 1
                if stale >= 3:
                    stop = "plateau"
                    break
        return dict(
            baseline=base.model_dump(),
            selected=incumbent.model_dump(),
            round=parent,
            start=stats(batches[0]),
            end=stats(batches[parent]),
            stop=stop,
        )

    async def evaluate(self, cases, frozen):
        arms = {"baseline": Harness(**frozen["baseline"])}
        if frozen["selected"] != frozen["baseline"]:
            arms["selected"] = Harness(**frozen["selected"])
        trials = []
        for n in (1, 2, 3):
            rows = await self.batch(f"test/{n}", cases, arms, n)
            if "selected" not in rows:
                rows["selected"] = rows["baseline"]
            trial = {a: stats(r) for a, r in rows.items()}
            trials.append(dict(**trial, **compare(rows["baseline"], rows["selected"])))
            save(self.path / "trials.json", trials)
        return trials
