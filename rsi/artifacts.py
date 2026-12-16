"""The complete mutable surface. Qwen gets a fresh read-only view on each turn."""

import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Literal
from pydantic import BaseModel, Field
from pydantic_ai import Tool


class Program(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{2,31}$")
    description: str = Field(min_length=10, max_length=300)
    code: str = Field(min_length=4, max_length=5000)

    def run(self, public, data=""):
        try:
            process = subprocess.run(
                [sys.executable, "-I", str(Path(__file__).with_name("worker.py"))],
                input=json.dumps(dict(input=public, data=data, code=self.code)),
                capture_output=True,
                text=True,
                env={},
                timeout=2,
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Time limit exceeded") from exc
        result = process.stdout.strip()
        if process.returncode or result in ("", "null") or len(result) > 5000:
            raise ValueError(
                process.stderr[:300]
                or "Return a non-null JSON value under 5000 characters."
            )
        return result

    def bind(self, public):
        def invoke(data: str = "") -> str:
            try:
                return self.run(public, data)
            except ValueError as exc:
                return f"Tool error: {exc}"

        return Tool(invoke, name=self.name, description=self.description)


class Skill(BaseModel):
    triggers: list[str] = Field(min_length=1, max_length=10)
    steps: str = Field(min_length=8, max_length=1200)


class Harness(BaseModel, frozen=True, extra="forbid"):
    prompt: str = Field(min_length=12, max_length=1500)
    memory: str = Field(default="", max_length=1200)
    skill: Skill | None = None
    program: Program | None = None
    workflow: Literal["standard", "review", "prefetch"] = "standard"

    def instructions(self, question):
        text = self.prompt
        if self.memory:
            text += "\nMEMORY.md\n" + self.memory
        if self.skill and any(
            k.casefold() in question.casefold() for k in self.skill.triggers
        ):
            text += "\nRelevant procedure:\n" + self.skill.steps
        return text


class Change(BaseModel, extra="forbid"):
    kind: Literal["prompt", "memory", "skill", "tool", "workflow", "stop"]
    evidence: list[str] = Field(
        min_length=1, max_length=5, description="Bare development IDs only"
    )
    hypothesis: str = Field(min_length=30, max_length=600)
    content: str = Field(
        default="",
        max_length=5000,
        description="Entire replacement text, JS function body, or workflow value",
    )
    name: str = ""
    description: str = ""
    triggers: list[str] = Field(default_factory=list)
    example_data: str = Field(default="", max_length=800)

    def apply(self, current, examples, native):
        if not set(self.evidence) <= examples.keys():
            raise ValueError("Cite development IDs only")
        if re.match(r"(?i)\s*(placeholder|todo|tbd)\b", self.hypothesis):
            raise ValueError("Explain the observed evidence")
        if self.kind == "stop":
            return current
        fields = current.model_dump()
        if self.kind == "skill":
            fields["skill"] = Skill(triggers=self.triggers, steps=self.content)
        elif self.kind == "tool":
            if self.name in native or self.name == "submit":
                raise ValueError("Choose a new tool name")
            program = Program(
                name=self.name, description=self.description, code=self.content
            )
            for case in list(examples.values())[:2]:
                program.run(case, self.example_data)
            fields["program"] = program
        else:
            fields[self.kind] = self.content
        proposed = Harness(**fields)
        if proposed == current:
            raise ValueError("Change one artifact or explicitly stop")
        if proposed.workflow == "prefetch" and not (
            proposed.program or "describe_schema" in native
        ):
            raise ValueError("Prefetch requires an installed helper or describe_schema")
        return proposed
