from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from rsi.ledger import Ledger, BudgetReached, scope, QWEN, PRICE, httpx


class CostTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "calls.jsonl"
        self.ledger = Ledger(self.file, 0.04)
        self.addCleanup(self.ledger.file.close)
        scope.set("trial/a/")

    def req(self):
        return httpx.Request(
            "POST",
            "https://example.invalid",
            json={"model": QWEN, "provider": {"max_price": PRICE}},
        )

    async def test_reservation_restart_settle(self):
        request = self.req()
        await self.ledger.reserve(request)
        with self.assertRaises(BudgetReached):
            await self.ledger.reserve(self.req())
        response = httpx.Response(
            200,
            request=request,
            json={
                "usage": {"prompt_tokens": 10, "completion_tokens": 8, "cost": 0.001}
            },
        )
        await self.ledger.settle(response)
        self.assertEqual(self.ledger.total()["cost"], 0.001)
        self.assertEqual(self.ledger.total("other")["calls"], 0)
        self.ledger.file.close()
        recovered = Ledger(self.file, 0.04)
        self.addCleanup(recovered.file.close)
        self.assertEqual(recovered.total()["input"], 10)
        self.assertEqual(recovered.total()["calls"], 1)
        await recovered.reserve(self.req())
        self.assertEqual(recovered.total()["unpriced"], 1)

    async def test_missing_price(self):
        req = self.req()
        await self.ledger.reserve(req)
        reserve = self.ledger.total()["cost"]
        await self.ledger.settle(httpx.Response(500, request=req))
        self.assertEqual(self.ledger.total()["cost"], reserve)
        self.assertGreater(reserve, 0)
