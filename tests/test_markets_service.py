import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from services.markets import (
    CURRENCY_RATES,
    MarketsService,
    format_change,
    format_price,
    format_rate,
    normalize_graph,
)


class FormatTest(unittest.TestCase):
    """Reference formatting helpers."""

    def test_reference_formatting_and_graph(self):
        self.assertEqual(format_price(None), "--")
        self.assertEqual(format_price(1234.5, "eur"), "€1,234.50")
        self.assertEqual(format_price(1234.5, "nzd"), "NZ$1,234.50")
        self.assertEqual(format_price(1000.125), "$1,000.13")
        self.assertEqual(format_price(0.005), "$0.0050")
        self.assertEqual(format_price(0.00001), "$0.000010")
        self.assertEqual(format_change(2.5), "+2.50%")
        self.assertEqual(format_change(None), "--")
        self.assertEqual(format_rate(None), "--")
        self.assertEqual(format_rate(0.936067), "0.936067")
        self.assertEqual(format_rate(1.23456), "1.2346")
        self.assertEqual(format_rate(162.73), "162.730")
        self.assertEqual(format_rate(1234.5), "1,234.50")
        self.assertEqual(normalize_graph([]), [0.5] * 4)
        self.assertEqual(normalize_graph([1, 2, 3]), [0.08, 0.5, 0.9199999999999999])


class ServiceTest(unittest.TestCase):
    """Market polling, Wise currency rates, and persistence."""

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
        self.wise = {code: [0.9, 0.95, 1.0] for code, _name, _symbol in CURRENCY_RATES}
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
        self.service = MarketsService(client=self.client, state_path=self.path)
        self.addCleanup(self.service.stop)
        self.service.configure({})

    def respond(self, request):
        url = str(request.url)
        if "simple/price" in url:
            return httpx.Response(200, json=self.rates)
        if "coins/markets" in url:
            return httpx.Response(200, json=self.market)
        if "frankfurter" in url:
            wise = self.wise
            max_len = max(
                (len(v) for v in wise.values() if isinstance(v, list)), default=0
            )
            if max_len == 0:
                return httpx.Response(500)
            rates = {}
            for index in range(max_len):
                day = f"2025-01-{index + 1:02d}"
                day_rates = {}
                for code, values in wise.items():
                    if isinstance(values, list) and index < len(values):
                        day_rates[code] = values[index]
                rates[day] = day_rates
            return httpx.Response(
                200,
                json={
                    "amount": 1.0,
                    "base": "USD",
                    "start_date": "2025-01-01",
                    "end_date": f"2025-01-{max_len:02d}",
                    "rates": rates,
                },
            )
        return httpx.Response(500)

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

    def test_configure_applies_coin_and_exchange_currencies(self):
        self.service.configure({"coin_currency": "eur", "exchange_currency": "npr"})
        self.assertEqual(self.service.snapshot.coin_currency, "eur")
        self.assertEqual(self.service.snapshot.exchange_currency, "NPR")

    def test_saved_dashboard_currency_overrides_config(self):
        self.service.set_coin_currency("cny")
        self.service.set_exchange_currency("GBP")
        self.service.configure({"coin_currency": "eur", "exchange_currency": "npr"})
        self.assertEqual(self.service.snapshot.coin_currency, "cny")
        self.assertEqual(self.service.snapshot.exchange_currency, "GBP")

    def test_stablecoin_rates_are_one_to_one(self):
        self.service.refresh()
        for currency in ("usd", "usdt", "usdc"):
            self.service.set_coin_currency(currency)
            self.assertEqual(self.service.snapshot.assets[0].price, 100)

    def test_display_currency_converts_using_wise_rate(self):
        self.wise["NZD"] = [1.5, 1.6, 1.7]
        self.service.refresh()
        self.service.set_coin_currency("nzd")
        self.assertEqual(self.service.snapshot.assets[0].price, 170)

    def test_missing_fiat_rates_use_cached_fallback(self):
        self.wise["CNY"] = []
        self.rates = {"bitcoin": {"usd": 100, "cny": 700}}
        self.service._rates_due = 0
        self.service.refresh()
        self.service.set_coin_currency("cny")
        self.assertEqual(self.service.snapshot.assets[0].price, 700)
        self.rates = {"bitcoin": {"usd": 100}}
        self.service._rates_due = 0
        self.service.refresh()
        self.assertEqual(self.service.snapshot.assets[0].price, 700)

    def test_wise_currency_rates_and_history(self):
        self.service.refresh()
        currencies = {c.code: c for c in self.service.snapshot.currencies}
        eur = currencies["EUR"]
        self.assertEqual(eur.rate, 1.0)
        self.assertAlmostEqual(eur.change_24h, 11.1111111111)
        self.assertEqual(len(eur.history), 3)
        self.assertNotEqual(eur.graph_values, [0.5] * 4)
        self.assertIn("NZD", currencies)
        self.assertIn("NPR", currencies)
        self.assertEqual(self.service.snapshot.exchange_currency, "USD")

    def test_exchange_currency_converts_rates_and_includes_usd(self):
        self.wise["EUR"] = [0.5, 0.5, 0.5]
        self.wise["GBP"] = [1.0, 2.0, 1.0]
        self.service.refresh()
        self.service.set_exchange_currency("EUR")
        snapshot = self.service.snapshot
        self.assertEqual(snapshot.exchange_currency, "EUR")
        currencies = {c.code: c for c in snapshot.currencies}
        self.assertNotIn("EUR", currencies)
        self.assertAlmostEqual(currencies["USD"].rate, 2.0)
        self.assertAlmostEqual(currencies["GBP"].rate, 2.0)
        self.assertEqual(currencies["GBP"].history, [2.0, 4.0, 2.0])
        self.assertAlmostEqual(currencies["GBP"].change_24h, 0.0)

    def test_invalid_exchange_currency_is_ignored(self):
        self.service.set_exchange_currency("XYZ")
        self.assertEqual(self.service.snapshot.exchange_currency, "USD")

    def test_wise_failure_keeps_last_good_currency_rate(self):
        self.service.refresh()
        self.wise["EUR"] = []
        self.service.refresh()
        eur = next(c for c in self.service.snapshot.currencies if c.code == "EUR")
        self.assertEqual(eur.rate, 1.0)
        self.assertEqual(len(eur.history), 3)

    def test_wise_invalid_values_are_ignored(self):
        self.wise["EUR"] = [0.9, None, "bad", -1, 0, 1.0]
        self.service.refresh()
        eur = next(c for c in self.service.snapshot.currencies if c.code == "EUR")
        self.assertEqual(eur.rate, 1.0)
        self.assertEqual(eur.history, [0.9, 1.0])

    def test_state_round_trip_and_stop(self):
        self.service.refresh()
        self.service.set_coin_currency("eur")
        self.service.set_exchange_currency("NPR")
        self.service.stop()
        other = MarketsService(client=self.client, state_path=self.path)
        self.addCleanup(other.stop)
        self.assertEqual(other.snapshot.coin_currency, "eur")
        self.assertEqual(other.snapshot.exchange_currency, "NPR")
        self.assertIn("USD", {c.code for c in other.snapshot.currencies})
        self.assertTrue(self.remove_source.called)

    def test_non_finite_fx_ratio_preserves_cached_rate(self):
        self.wise["CNY"] = []
        self.service._rates["cny"] = 7
        self.service.set_coin_currency("cny")
        self.rates = {"bitcoin": {"usd": 1e-300, "cny": 1e300}}
        self.service._rates_due = 0
        self.service.refresh()
        self.assertEqual(self.service.snapshot.rates["cny"], 7)

    def test_conversion_overflow_is_unavailable_not_infinite(self):
        self.market = [{"id": "bitcoin", "current_price": 1e308}]
        self.wise["CNY"] = [7.0]
        self.service.refresh()
        self.service.set_coin_currency("cny")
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

    def test_state_file_can_be_loaded_as_json(self):
        self.service.refresh()
        payload = json.loads(self.path.read_text())
        self.assertIn("exchange_history", payload)
        self.assertNotIn("wallets", payload)
