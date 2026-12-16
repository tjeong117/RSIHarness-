"""GLM gets all development verdicts, limited examples and tools to investigate details."""

import asyncio
import json
from pathlib import Path
from pydantic_ai import Agent, ModelRetry, ToolOutput, capture_run_messages
from pydantic_ai.capabilities import PrepareTools
from pydantic_ai.usage import UsageLimits
from .benchmarks.bfcl import BFCL
from .diagnostics import simulator_tool
from .glm_tools import Proposal, development_tools
from .ledger import SETTINGS, scope

INSTRUCTIONS = Path(__file__).with_name("glm.md").read_text()


def card(row):
    turns = row["turns"]
    index = next((i for i, t in enumerate(turns) if t["error"]), len(turns) - 1)
    first = turns[index]
    return dict(
        correct=row["correct"],
        error=first["error"],
        turn=index,
        calls=row["calls"],
        task=first["question"][: 650 if first["error"] else 230],
        submitted=str(first["answer"])[: 450 if first["error"] else 120],
        tools=[x["tool"] for x in first["trace"] if x["type"] == "tool-call"][:12],
    )


def regressions(batches, lesson):
    """Compare the same turn in both runs, even when the rejected one ended early."""

    def context(row, index):
        turns = row["turns"]
        if index >= len(turns):
            return None
        previous = turns[index - 1]["trace"] if index else []
        return dict(
            previous_result=next(
                (
                    e["value"][:240]
                    for e in reversed(previous)
                    if e["type"] == "tool-return"
                ),
                None,
            ),
            calls=[
                [e["tool"], e["value"][:220]]
                for e in turns[index]["trace"]
                if e["type"] == "tool-call"
            ][:6],
        )

    pairs = {}
    for key in lesson["losses"][:3]:
        lost = batches[lesson["round"]][key]
        failed = card(lost)
        index = failed["turn"]
        pairs[key] = dict(
            round=lesson["round"],
            turn=index,
            error=failed["error"],
            task=failed["task"],
            passing=context(batches[lesson["parent"]][key], index),
            failing=context(lost, index),
        )
    return pairs


async def review(model, tag, harness, worlds, batches, incumbent, lessons, events):
    """Build the review packet, run GLM and return the validated candidate to the loop."""
    scope.set(tag)
    examples = {k: t.public(0) for k, t in worlds.items()}
    native = sorted(
        {
            getattr(t, "name", None) or t.__name__
            for world in worlds.values()
            for t in world.tools()
        }
    )

    inspect_trace, try_tool = development_tools(worlds, batches, incumbent, events)
    first = next(iter(worlds.values()))
    output = first.output
    packet = dict(
        harness=harness.model_dump(),
        public_input_example=next(iter(examples.values())),
        submission_schema=output.model_json_schema() if output is not str else "text",
        tools=native,
        incumbent=incumbent,
        lessons=lessons,
        requests_per_turn=7,
        output_tokens=2048,
        outcomes={k: card(r) for k, r in batches[incumbent].items()},
        solved_by_round={
            i: [k for k, row in batch.items() if row["correct"]]
            for i, batch in batches.items()
        },
        tasks_calling_helper_by_round={
            lesson["round"]: sum(
                any(
                    t["type"] == "tool-call" and t["tool"] == lesson["edit"]["name"]
                    for turn in row["turns"]
                    for t in turn["trace"]
                )
                for row in batches[lesson["round"]].values()
            )
            for lesson in lessons
            if lesson["edit"]["kind"] == "tool"
        },
    )
    if lessons and lessons[-1]["losses"]:
        packet["last_regressions"] = regressions(batches, lessons[-1])
    tools = [inspect_trace, try_tool]
    if isinstance(first, BFCL):
        tools.append(
            simulator_tool(worlds, batches[incumbent], packet["outcomes"], events)
        )
    if harness.program and harness.workflow == "prefetch":
        # A helper can be right when invoked with data but wrong at turn start.
        packet["automatic_previews"] = {
            key: try_tool(key, harness.program.code) for key in list(examples)[:2]
        }

    async def reserve(ctx, tools):
        return [] if ctx.usage.requests >= 2 else tools

    agent = Agent(
        model,
        tools=tools,
        output_type=ToolOutput(Proposal, name="propose"),
        instructions=INSTRUCTIONS,
        capabilities=[PrepareTools(reserve)],
        retries=2,
        model_settings=SETTINGS,
    )

    candidate = None

    @agent.output_validator
    def validate(edit):
        nonlocal candidate
        try:
            candidate = edit.apply(harness, examples, native, lessons)
        except ValueError as exc:
            raise ModelRetry(str(exc)[:450]) from exc
        return edit

    with capture_run_messages() as messages:
        try:
            async with asyncio.timeout(160):
                result = await agent.run(
                    json.dumps(packet),
                    usage_limits=UsageLimits(request_limit=5, total_tokens_limit=70000),
                )
        finally:
            for message in messages:
                for part in message.parts:
                    if part.part_kind == "tool-call":
                        events.append({"tool": part.tool_name})
                    if part.part_kind == "retry-prompt":
                        events.append({"retry": str(part.content)[:350]})
    return result.output, candidate
