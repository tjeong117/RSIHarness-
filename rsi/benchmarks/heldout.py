"""Validate an optional external case list for frozen replay only."""

from pydantic import BaseModel, PositiveInt, TypeAdapter
from . import bfcl, bird, dyck


class Puzzle(BaseModel, extra="forbid"):
    jug_capacities: tuple[PositiveInt, PositiveInt, PositiveInt]
    target: PositiveInt


def fresh_cases(name, path, split):
    if name == "jugs":
        tasks = TypeAdapter(list[Puzzle]).validate_json(path.read_bytes(), strict=True)
        cases = [p.model_dump(mode="json") for p in tasks]

        def identity(case):
            return tuple(sorted(case["jug_capacities"])), case["target"]

    else:
        ids = TypeAdapter(list[int | str]).validate_json(path.read_bytes(), strict=True)
        cases = [str(i) for i in ids]
        identity = str

    seen = {identity(case) for part in split.values() for case in part.values()}
    keys = {identity(case) for case in cases}
    if not cases or len(keys) != len(cases) or keys & seen:
        raise ValueError(
            "Expected a nonempty list of distinct, previously unused cases"
        )
    if name != "jugs":
        available = {
            "dyck": lambda: {str(i) for i in range(len(dyck.dataset()))},
            "bfcl": lambda: bfcl.dataset()[0].keys(),
            "bird": lambda: bird.dataset()[0].keys(),
        }
        if not keys <= available[name]():
            raise ValueError(f"Unknown or unsupported {name} task ID")
    return {f"case{i:04d}": case for i, case in enumerate(cases)}
