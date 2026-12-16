"""Development-only replays on copies of the local BFCL simulator."""

from copy import deepcopy
import json
from typing import Annotated

from pydantic import BaseModel, Field


class SimCall(BaseModel, extra="forbid"):
    tool: str
    args: dict


def changed_fields(actual, expected, path, public_fields):
    """Return paths through shared fields, never reference values or missing keys."""
    if actual == expected:
        return
    if isinstance(actual, list) and isinstance(expected, list):
        if len(actual) != len(expected):
            yield path + ".length"
        for i, (a, b) in enumerate(zip(actual, expected)):
            yield from changed_fields(a, b, f"{path}[{i}]", public_fields)
    elif isinstance(actual, dict) and isinstance(expected, dict):
        if actual.keys() != expected.keys():
            yield path + ".keys"
        for key in actual:
            if key in expected and actual[key] != expected[key]:
                # Dictionary keys can be account IDs. Only emit public field names.
                field = key if key in public_fields else "*"
                yield from changed_fields(
                    actual[key], expected[key], f"{path}.{field}", public_fields
                )
    else:
        yield path


def recorded(turn):
    if any(e["type"] == "retry-prompt" for e in turn["trace"]):
        raise ValueError("Ambiguous trace")
    return [
        SimCall(tool=e["tool"], args=json.loads(e["value"]))
        for e in turn["trace"]
        if e["type"] == "tool-call"
    ]


def replay(world, turns, index, replacement=None):
    """Recreate the successful prefix, then score one turn with the unmodified grader."""
    if not 0 <= index < len(turns):
        return {"error": "Unknown development turn"}
    sim = deepcopy(world)
    native = {t.name: t for t in sim.tools()}
    try:
        for i, turn in enumerate(turns[: index + 1]):
            trial = i == index and replacement is not None
            calls = replacement if trial else recorded(turn)
            outputs = [native[c.tool].function(**c.args) for c in calls]
            error = sim.grade(i, None)
            if not trial and error != turn["error"]:
                return {"error": "Could not reproduce the recorded verdict"}
            if i < index and error:
                return {"error": "Replay the first failing turn instead"}
    except (KeyError, TypeError, ValueError):
        return {"error": "Unknown native tool or invalid recorded arguments"}

    result = {"verdict": error or "pass"}
    if error.startswith("state mismatch"):
        state = sim.checker["state_checker"](sim.world, sim.oracle)
        fields = {"status", "balance"}
        for tool in native.values():
            fields.update(tool.tool_def.parameters_json_schema.get("properties", {}))
        result["fields"] = [
            path
            for name, pair in state["details"]["differences"].items()
            for path in changed_fields(
                pair["model"], pair["ground_truth"], name, fields
            )
        ][:8]
    if replacement is not None:
        result["returns"] = [str(output)[:350] for output in outputs]
    return result


def simulator_tool(worlds, rows, cards, events):
    for key, card in cards.items():
        if card["error"]:
            card["replay"] = replay(worlds[key], rows[key]["turns"], card["turn"])

    def replay_turn(
        task_id: str,
        turn: int,
        calls: Annotated[list[SimCall], Field(max_length=6)],
    ) -> dict:
        """Replace one zero-based development turn with a full list of native calls.

        Earlier turns come from the incumbent. A fresh simulator reports tool returns,
        differing fields and this turn's verdict. No scores or persistent state change.
        """
        if task_id not in worlds:
            return {"error": "Unknown development task"}
        result = replay(worlds[task_id], rows[task_id]["turns"], turn, calls)
        events.append(
            {"replay": task_id, "turn": turn, "verdict": result.get("verdict")}
        )
        return result

    return replay_turn
