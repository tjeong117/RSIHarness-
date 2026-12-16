"""One append-only receipt stream for Qwen and GLM, including in-flight reservations."""

from contextlib import asynccontextmanager
from contextvars import ContextVar
import fcntl
import json
import math
import os
import time
from uuid import uuid4

import httpx2 as httpx
from dotenv import load_dotenv
from openai import AsyncOpenAI
from pydantic_ai.models.openrouter import OpenRouterModel
from pydantic_ai.providers.openrouter import OpenRouterProvider
from .benchmarks import ROOT

ENDPOINT = "https://openrouter.ai/api/v1"
QWEN = "qwen/qwen3.6-35b-a3b"
GLM = "z-ai/glm-5.3"
PRICE = {"prompt": 2, "completion": 6}
SETTINGS = {
    "temperature": 0,
    "max_tokens": 2048,
    "openrouter_reasoning": {"effort": "low"},
    "openrouter_provider": {"require_parameters": True, "max_price": PRICE},
}
scope = ContextVar("attempt")


class BudgetReached(RuntimeError):
    pass


class Ledger:
    def __init__(self, path, budget):
        if not 0 < budget <= 6:
            raise ValueError("Budget must be in (0,6] USD")
        self.file = path.open("a+")
        fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.budget = budget
        self.file.seek(0)
        self.calls = {r["id"]: r for r in map(json.loads, self.file)}

    def log(self, row):
        self.calls[row["id"]] = row
        print(json.dumps(row), file=self.file, flush=True)

    async def reserve(self, req):
        body = json.loads(req.content)
        model = body["model"]
        if model not in (QWEN, GLM) or body["provider"]["max_price"] != PRICE:
            raise ValueError("Unexpected model or missing price ceiling")
        # Conservatively allow a token per UTF-8 byte plus framing. Unknown prices stay reserved.
        bound = (
            1.25
            * (
                (len(req.content) + 4096) * PRICE["prompt"]
                + SETTINGS["max_tokens"] * PRICE["completion"]
            )
            / 1e6
        )
        if sum(x["cost"] for x in self.calls.values()) + bound > self.budget:
            raise BudgetReached(
                "Reservation would exceed the shared cap. Completed rows are saved."
            )
        row = dict(
            id=uuid4().hex,
            tag=scope.get(),
            model=model,
            cost=bound,
            priced=False,
            start=time.time(),
        )
        req.extensions["receipt"] = row
        self.log(row)

    async def settle(self, response):
        row = response.request.extensions["receipt"]
        info = {}
        if response.is_success:
            await response.aread()
            info = response.json()
        u = info.get("usage") or {}
        price = u.get("cost")
        if isinstance(price, (int, float)) and math.isfinite(price) and price >= 0:
            row.update(cost=price, priced=True)
        self.log(
            dict(
                row,
                status=response.status_code,
                provider=info.get("provider"),
                generation=info.get("id"),
                elapsed=time.time() - row["start"],
                input=u.get("prompt_tokens", 0),
                output=u.get("completion_tokens", 0),
            )
        )

    def total(self, prefix=""):
        rows = [x for x in self.calls.values() if x["tag"].startswith(prefix)]
        return dict(
            calls=len(rows),
            unpriced=sum(not x["priced"] for x in rows),
            **{
                key: sum(x.get(key, 0) or 0 for x in rows)
                for key in ("input", "output", "cost")
            },
        )


@asynccontextmanager
async def models(ledger, learn):
    load_dotenv(ROOT / ".env")
    key = (
        os.getenv("OPENROUTER_API_KEY")
        or os.getenv("OPENROUTER_KEY")
        or os.getenv("API_KEY")
    )
    if not key:
        raise SystemExit(
            "Set OPENROUTER_API_KEY in your environment or the project .env file."
        )
    async with httpx.AsyncClient(
        timeout=95,
        event_hooks={"request": [ledger.reserve], "response": [ledger.settle]},
    ) as client:
        api = AsyncOpenAI(
            api_key=key, base_url=ENDPOINT, http_client=client, max_retries=0
        )
        provider = OpenRouterProvider(openai_client=api)
        yield (
            OpenRouterModel(QWEN, provider=provider),
            OpenRouterModel(GLM, provider=provider) if learn else None,
        )
