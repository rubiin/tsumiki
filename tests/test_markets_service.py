import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from services.markets import (
    MarketsService,
    detect_chain,
    format_change,
    format_price,
    is_valid_address,
    normalize_graph,
    short_address,
)

ETH = "0x" + "a" * 40
BTC = "1" + "A" * 33
SOL = "B" * 44


class FormatTest(unittest.TestCase):
    """Reference formatting and address validation."""

    def test_reference_formatting_and_graph(self):
        self.assertEqual(format_price(None), "--")
        self.assertEqual(format_price(1234.5, "eur"), "€1,234.50")
        self.assertEqual(format_price(1000.125), "$1,000.13")
        self.assertEqual(format_price(0.005), "$0.0050")
        self.assertEqual(format_price(0.00001), "$0.000010")
        self.assertEqual(format_change(2.5), "+2.50%")
        self.assertEqual(format_change(None), "--")
        self.assertEqual(normalize_graph([]), [0.5] * 4)
        self.assertEqual(normalize_graph([1, 2, 3]), [0.08, 0.5, 0.9199999999999999])
        self.assertEqual(short_address(ETH), "0xaaaa...aaaaa")

    def test_reference_address_formats_and_invalid_inputs(self):
        for address, chain in [
            (ETH, "ETH"),
            (BTC, "BTC"),
            (SOL, "SOL"),
            ("bc1" + "q" * 39, "BTC"),
        ]:
            with self.subTest(address=address):
                self.assertEqual(detect_chain(address), chain)
                self.assertTrue(is_valid_address(address))
        for address in ["", None, "0x" + "g" * 40, "1" + "0" * 33, "bc1" + "/" * 39]:
            with self.subTest(address=address):
                self.assertFalse(is_valid_address(address))


class ServiceTest(unittest.TestCase):
    """Market polling, persistence, wallet balances, and alerts."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "state.json"
        self.market = [
            {
                "id": "bitcoin",
                "current_price": 100,
                "price_change_percentage_24h": 2,
                "total_volume": 10,
                "high_24h": 110,
                "low_24h": 90,
                "sparkline_in_7d": {"price": list(range(1, 41))},
            }
        ]
        self.rates = {"bitcoin": {"usd": 100, "cny": 700, "eur": 90}}
        self.balance = 100000000
        self.tx = 1
        self.fail_wallet = False
        self.fail_nonce = False
        self.notifications = []
        self.client = httpx.Client(transport=httpx.MockTransport(self.respond))
        self.addCleanup(self.client.close)
        self.patches = [
            patch("services.markets.idle_add", side_effect=lambda f, *a: f(*a)),
            patch("services.markets.GLib.timeout_add_seconds", return_value=42),
            patch("services.markets.GLib.source_remove"),
            patch("services.markets.Thread"),
        ]
        mocks = []
        for p in self.patches:
            mocks.append(p.start())
            self.addCleanup(p.stop)
        self.remove_source = mocks[2]
        mocks[-1].side_effect = lambda target, **kw: type(
            "Immediate", (), {"start": lambda self: target()}
        )()
        self.service = MarketsService(
            client=self.client,
            state_path=self.path,
            notify=lambda title, body: self.notifications.append((title, body)),
        )
        self.addCleanup(self.service.stop)
        self.service.configure({})

    def respond(self, request):
        if "simple/price" in str(request.url):
            return httpx.Response(200, json=self.rates)
        if "coins/markets" in str(request.url):
            return httpx.Response(200, json=self.market)
        if "mempool.space" in str(request.url):
            if self.fail_wallet:
                return httpx.Response(500)
            return httpx.Response(
                200,
                json={
                    "chain_stats": {
                        "funded_txo_sum": self.balance,
                        "spent_txo_sum": 0,
                        "tx_count": self.tx,
                    },
                    "mempool_stats": {
                        "funded_txo_sum": 0,
                        "spent_txo_sum": 0,
                        "tx_count": 0,
                    },
                },
            )
        payload = json.loads(request.content)
        if payload["method"] == "eth_getBalance":
            return httpx.Response(
                200,
                json={"jsonrpc": "2.0", "id": 1, "result": hex(self.balance * 10**10)},
            )
        if payload["method"] == "eth_getTransactionCount":
            if self.fail_nonce:
                return httpx.Response(
                    200,
                    json={
                        "jsonrpc": "2.0",
                        "id": 2,
                        "error": {"code": -1, "message": "failed"},
                    },
                )
            return httpx.Response(
                200, json={"jsonrpc": "2.0", "id": 2, "result": hex(self.tx)}
            )
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": 1, "result": {"value": self.balance * 10}},
        )

    def test_partial_market_response_keeps_last_good_values(self):
        self.service.refresh()
        asset = self.service.snapshot.assets[0]
        self.assertEqual(asset.price, 100)
        self.assertEqual(len(asset.history), 36)
        self.market = [{"id": "bitcoin", "current_price": None}]
        self.service.refresh()
        asset = self.service.snapshot.assets[0]
        self.assertEqual((asset.price, asset.change_24h), (100, 2))

    def test_non_finite_prices_are_rejected(self):
        self.service.refresh()
        self.market = [{"id": "bitcoin", "current_price": float("nan")}]
        self.service.refresh()
        self.assertEqual(self.service.snapshot.assets[0].price, 100)

    def test_stablecoin_rates_are_one_to_one(self):
        self.service.refresh()
        for currency in ("usd", "usdt", "usdc"):
            self.service.set_currency(currency)
            self.assertEqual(self.service.snapshot.assets[0].price, 100)

    def test_missing_fiat_rates_use_cached_fallback(self):
        self.service.refresh()
        self.service.set_currency("cny")
        self.assertEqual(self.service.snapshot.assets[0].price, 700)
        self.rates = {"bitcoin": {"usd": 100}}
        self.service.refresh()
        self.assertEqual(self.service.snapshot.assets[0].price, 700)

    def test_duplicate_wallet_rejected_case_insensitively(self):
        self.assertEqual(self.service.add_wallet(ETH), (True, None))
        self.assertEqual(
            self.service.add_wallet(ETH.upper()), (False, "duplicate_address")
        )

    def test_first_poll_is_silent(self):
        self.service.add_wallet(BTC)
        self.service.refresh()
        self.assertEqual(self.notifications, [])
        self.assertEqual(self.service.snapshot.wallets[0].balance, 1)

    def test_balance_and_transaction_alert_thresholds(self):
        self.service.add_wallet(BTC)
        self.service.refresh()
        self.balance += 50
        self.service.refresh()
        self.assertEqual(self.notifications, [])
        self.balance += 200
        self.service.refresh()
        self.assertEqual(len(self.notifications), 1)
        self.tx += 1
        self.service.refresh()
        self.assertEqual(len(self.notifications), 2)

    def test_exact_balance_threshold_is_silent(self):
        self.balance = 200000000
        self.service.add_wallet(BTC)
        self.service.refresh()
        self.balance += 100
        self.service.refresh()
        self.assertEqual(self.notifications, [])

    def test_wallet_fetch_failure_keeps_last_balance(self):
        self.service.add_wallet(BTC)
        self.service.refresh()
        self.fail_wallet = True
        self.service.refresh()
        self.assertEqual(self.service.snapshot.wallets[0].balance, 1)
        self.assertEqual(self.notifications, [])

    def test_state_round_trip_and_stop(self):
        self.service.add_wallet(ETH, "Savings")
        self.service.refresh()
        self.service.set_currency("eur")
        self.service.toggle_notifications()
        self.service.stop()
        other = MarketsService(client=self.client, state_path=self.path)
        self.addCleanup(other.stop)
        self.assertEqual(other.snapshot.wallets[0].label, "Savings")
        self.assertEqual(other.snapshot.currency, "eur")
        self.assertFalse(other.snapshot.notify_enabled)
        self.assertTrue(self.remove_source.called)

    def test_eth_nonce_failure_does_not_discard_successful_balance(self):
        self.service.add_wallet(ETH)
        self.service.refresh()
        self.balance += 200
        self.fail_nonce = True
        self.service.refresh()
        wallet = self.service.snapshot.wallets[0]
        self.assertAlmostEqual(wallet.balance, 1.000002)
        self.assertEqual(wallet.tx_count, 1)

    def test_malformed_wallets_on_disk_are_skipped(self):
        self.path.write_text(
            json.dumps(
                {
                    "wallets": [
                        {
                            "id": "bad",
                            "address": "bad",
                            "chain": "unknown",
                            "label": "bad",
                            "balance": 0,
                        },
                        {
                            "id": "good",
                            "address": ETH,
                            "chain": "ETH",
                            "label": "good",
                            "balance": 1,
                        },
                        {
                            "id": "duplicate",
                            "address": ETH.upper(),
                            "chain": "ETH",
                            "label": "duplicate",
                            "balance": 1,
                        },
                    ]
                }
            )
        )
        other = MarketsService(client=self.client, state_path=self.path)
        self.addCleanup(other.stop)
        self.assertEqual([wallet.id for wallet in other.snapshot.wallets], ["good"])

    def test_sol_has_no_transaction_alert(self):
        self.service.add_wallet(SOL)
        self.service.refresh()
        self.tx += 1
        self.service.refresh()
        self.assertEqual(self.notifications, [])
        self.assertIsNone(self.service.snapshot.wallets[0].tx_count)

    def test_non_finite_fx_ratio_preserves_cached_rate(self):
        self.service.set_currency("cny")
        self.rates = {"bitcoin": {"usd": 1e-300, "cny": 1e300}}
        self.service._rates_due = 0
        self.service.refresh()
        self.assertEqual(self.service.snapshot.rates["cny"], 7)

    def test_conversion_overflow_is_unavailable_not_infinite(self):
        self.market = [{"id": "bitcoin", "current_price": 1e308}]
        self.service.set_currency("cny")
        self.service.refresh()
        self.assertIsNone(self.service.snapshot.assets[0].price)

    def test_stopped_service_discards_pending_worker_result(self):
        self.market = [{"id": "bitcoin", "current_price": 500}]
        worker = []
        with patch("services.markets.Thread") as thread:
            thread.side_effect = lambda target, **kw: type(
                "Pending", (), {"start": lambda _: worker.append(target)}
            )()
            self.service.refresh()
        self.service.stop()
        worker[0]()
        self.assertEqual(self.service.snapshot.assets[0].price, 100)
