"""Reasoning Gym Jugs. Neutral wording, upstream simulator, binary success."""

import math
import re
from collections import deque
from functools import cache, reduce
from random import Random
from typing import Any, Optional
from pydantic import BaseModel, Field
from . import asset, functions, CACHE

REV = "1ac2f636792062624fcaa3a65dcf03772f79ca33"
URL = f"https://raw.githubusercontent.com/open-thought/reasoning-gym/{REV}/reasoning_gym/algorithmic/jugs.py"
HASH = "9a14c33afbb2fcf0b182d80a2c300ef62f42a70b04768032550020c50dfe0d8d"


@cache
def upstream():
    return functions(
        asset(CACHE / "jugs.py", URL, HASH),
        "min_moves_n",
        "generate_puzzle",
        "verify_solution",
        math=math,
        deque=deque,
        reduce=reduce,
        Random=Random,
        Optional=Optional,
        Any=Any,
    )


class Plan(BaseModel):
    moves: list[str] = Field(min_length=1, max_length=120)


class Jugs:
    prompt = "Solve the water measurement task. Use simulate to check a proposed sequence. Submit the complete move list from empty."
    output = Plan

    def __init__(self, case):
        self.puzzle = case
        self.verify = upstream()["verify_solution"]
        self.turns = [
            f"Three empty jugs A, B, C hold {case['jug_capacities']} litres respectively. "
            f"End with exactly {case['target']} litres in any one jug. "
            "Use 'fill A' to fill, 'empty B' to drain, 'pour A->B' to transfer until source empty or destination full. "
            "Use any jug labels. Any valid plan up to 120 moves works."
        ]

    def public(self, n):
        return {k: self.puzzle[k] for k in ("jug_capacities", "target")}

    def replay(self, moves):
        if len(moves) > 120 or any(
            not re.fullmatch(r"(fill|empty) [ABC]|pour [ABC]->[ABC]", m)
            or (m.startswith("pour") and m[5] == m[-1])
            for m in moves
        ):
            raise ValueError("Use at most 120 legal moves between distinct jugs.")
        return self.verify(self.puzzle, moves)

    def tools(self):
        def simulate(moves: list[str]) -> str:
            """Replay proposed moves from empty, returning (A,B,C) volumes at every step."""
            try:
                return str(self.replay(moves)[1])
            except ValueError as exc:
                return str(exc)

        return [simulate]

    def grade(self, n, answer):
        try:
            return "" if self.replay(answer.moves)[0] else "wrong final volumes"
        except ValueError:
            return "invalid move"
