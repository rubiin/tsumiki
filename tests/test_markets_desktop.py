import unittest

from modules.markets_desktop import MarketsDesktop
from services.markets import MarketAsset, MarketsSnapshot
from widgets.markets import DashboardButton


class MarketsDesktopTest(unittest.TestCase):
    """Desktop HUD rendering behavior."""

    def _snapshot(self, assets, total=123.45):
        return MarketsSnapshot(
            assets=assets,
            wallets=[],
            currency="usd",
            rates={"usd": 1.0},
            notify_enabled=True,
            widget_coin="BTC",
            total_valuation=total,
            is_updating=False,
            last_updated="12:34:56",
        )

    def test_hud_uses_configured_coin_or_first_market_fallback(self):
        assets = [
            MarketAsset("bitcoin", "BTC", "Bitcoin", "currency-bitcoin", price=100),
            MarketAsset("ethereum", "ETH", "Ethereum", "currency-ethereum", price=200),
        ]
        snapshot = self._snapshot(assets)

        self.assertIs(MarketsDesktop.select_asset(snapshot, "ETH"), assets[1])
        self.assertIs(MarketsDesktop.select_asset(snapshot, "DOGE"), assets[0])
        self.assertIsNone(MarketsDesktop.select_asset(self._snapshot([]), "BTC"))

    def test_hud_renders_price_change_graph_and_portfolio_total(self):
        asset = MarketAsset(
            "bitcoin",
            "BTC",
            "Bitcoin",
            "currency-bitcoin",
            price=100,
            change_24h=2.5,
            graph_values=[0.1, 0.9],
        )

        values = MarketsDesktop.render_values(self._snapshot([asset]), "BTC")

        self.assertEqual(values, {
            "symbol": "BTC",
            "name": "Bitcoin",
            "price": "$100.00",
            "change": "+2.50%",
            "graph": [0.1, 0.9],
            "total": "$123.45",
        })

    def test_dashboard_button_uses_shared_menu(self):
        self.assertIs(MarketsDesktop.dashboard_button_class(), DashboardButton)

    def test_hud_zero_portfolio_total_is_rendered(self):
        asset = MarketAsset(
            "bitcoin",
            "BTC",
            "Bitcoin",
            "currency-bitcoin",
            price=100,
        )

        values = MarketsDesktop.render_values(self._snapshot([asset], total=0), "BTC")

        self.assertEqual(values["total"], "$0.00")


if __name__ == "__main__":
    unittest.main()
