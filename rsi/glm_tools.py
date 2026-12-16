"""The two investigation tools available to GLM and the schema for its proposal."""

import json
from typing import Literal
from pydantic import ValidationError
from .artifacts import Change, Program


class Proposal(Change):
    """Development operations. Only the resulting Harness is given to Qwen."""

    kind: Literal["prompt", "memory", "skill", "tool", "workflow", "combine", "stop"]
    prefetch_tool: bool = False
    rounds: tuple[int, int] | None = None

    def apply(self, current, examples, native, lessons=()):
        if self.kind == "combine":
            if not self.rounds or not set(self.evidence) <= examples.keys():
                raise ValueError("Provide two prior rounds and development evidence")
            # Reuse exact edits, never model paraphrases or an untested merge.
            prior = {
                r["round"]: Proposal(**r["edit"])
                for r in lessons
                if not r["accept"] and r["edit"]["kind"] != "combine"
            }
            if not set(self.rounds) <= prior.keys():
                raise ValueError("Only rejected, individual edits can be combined")
            first, second = (prior[i] for i in self.rounds)
            if first.kind == second.kind:
                raise ValueError("Choose two different edit kinds")
            staged = first.apply(current, examples, native)
            return second.apply(staged, examples, native)
        candidate = super().apply(current, examples, native)
        if not self.prefetch_tool:
            return candidate
        if self.kind != "tool" or self.example_data:
            raise ValueError("Prefetch requires a new tool usable with empty data")
        return candidate.model_copy(update={"workflow": "prefetch"})


def preview(world, code, data):
    public = world.public(0)
    output = Program(name="preview", description="Development preview", code=code).run(
        public, data
    )
    result = dict(input=public, output=json.loads(output))
    if world.output is not str and len(world.turns) == 1:
        # Probe an explicit "answer" field as a possible single-field submission.
        # This is a reviewer diagnostic only. Qwen still has to submit its own answer.
        values = result["output"]
        fields = world.output.model_fields
        if isinstance(values, dict) and "answer" in values and len(fields) == 1:
            key = next(iter(fields))
            result["checked_field"] = f"answer as {key}"
            values = {key: values["answer"]}
        try:
            answer = world.output.model_validate(values)
        except ValidationError:
            result["verdict"] = "helper output only, not a complete submission"
        else:
            result["verdict"] = world.grade(0, answer) or "pass"
    return result


def development_tools(worlds, batches, incumbent, events):
    """Bind the tools to one development history. Neither tool can read a file by path."""

    def inspect_trace(task_id: str, round_number: int = -1, turn: int = 0) -> str:
        """Read a development turn. Default round is incumbent. Zero is baseline. Turns start at zero."""
        source = incumbent if round_number == -1 else round_number
        try:
            row = batches[source][task_id]["turns"][turn]
            # Preserve the submitted answer even when a large schema fills the trace.
            return json.dumps(
                dict(
                    answer=row["answer"],
                    error=row["error"],
                    question=row["question"],
                    trace=row["trace"],
                )
            )[:5000]
        except (IndexError, KeyError):
            return "Unknown development trace."

    def try_tool(task_id: str, code: str, data: str = "") -> str:
        """Preview JS on a dev input. A typed single-turn answer also gets a verifier verdict."""
        if task_id not in worlds:
            return "Unknown development ID."
        try:
            result = preview(worlds[task_id], code, data)
            events.append({"preview": task_id, "verdict": result.get("verdict")})
            return json.dumps(result)
        except ValueError as exc:
            return str(exc)[:350]

    return inspect_trace, try_tool
