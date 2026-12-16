"""BIG-Bench Hard Dyck languages. Exact match against the published completion."""

import json
from collections import Counter
from functools import cache
from pydantic import BaseModel, Field
from . import CACHE, asset

REV = "9ee07bd481feebf959a6b59d61ea57bdcf30964d"
URL = f"https://raw.githubusercontent.com/suzgunmirac/BIG-Bench-Hard/{REV}/bbh/dyck_languages.json"
HASH = "3f9badedf15c2be1ce53d94fdf016299bb30ba231ef087ab9f51a7ed6d0bdc25"


@cache
def dataset():
    path = asset(CACHE / "dyck_languages.json", URL, HASH)
    return json.loads(path.read_bytes())["examples"]


class Completion(BaseModel):
    closers: str = Field(max_length=250)


class Dyck:
    prompt = (
        "Track unmatched opening brackets in order. The counts tool can check quantities. "
        "Submit only the missing closing brackets separated by single spaces."
    )
    output = Completion

    def __init__(self, case):
        row = dataset()[int(case)]
        self.turns = [row["input"]]
        self.prefix = row["input"].split("Input: ")[1]
        self.target = row["target"]

    def public(self, n):
        return {"prefix": self.prefix}

    def tools(self):
        def counts() -> dict[str, int]:
            """Count occurrences of each symbol in the input."""
            return dict(Counter(self.prefix.split()))

        return [counts]

    def grade(self, n, answer):
        return "" if answer.closers == self.target else "completion mismatch"
