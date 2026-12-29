import unittest
from unittest import mock

from services.markets import CurrencyRate, MarketAsset
from widgets.markets import MarketsMenu, MarketsWidget, _configured_symbol


class MarketsWidgetBehaviorTest(unittest.TestCase):
    """Markets widget behavior without requiring a display."""

    def _assets(self):
        return [
            MarketAsset("bitcoin", "BTC", "Bitcoin", "currency-bitcoin"),
            MarketAsset("ethereum", "ETH", "Ethereum", "currency-ethereum"),
            MarketAsset("solana", "SOL", "Solana", "currency-solana"),
        ]

    def test_configured_symbol_is_normalized_and_defaults_to_btc(self):
        self.assertEqual(_configured_symbol({}), "BTC")
        self.assertEqual(_configured_symbol({"symbol": "eur"}), "EUR")

    def test_sync_keeps_configured_currency_symbol(self):
        widget = MarketsWidget.__new__(MarketsWidget)
        widget._menu = None
        widget._selected_symbol = "EUR"
        widget._update_ticker = mock.Mock()
        snapshot = mock.Mock(
            assets=self._assets(),
            currencies=[CurrencyRate("EUR", "Euro", "€", rate=0.92)],
            rates={"usd": 1.0, "eur": 0.92},
            coin_currency="usd",
            exchange_currency="USD",
        )

        widget._sync_snapshot(snapshot)

        self.assertEqual(widget._selected_symbol, "EUR")
        self.assertIn("USD", [currency.code for currency in widget._currencies])

    def test_sync_keeps_exchange_base_currency_as_symbol(self):
        widget = MarketsWidget.__new__(MarketsWidget)
        widget._menu = None
        widget._selected_symbol = "NZD"
        widget._update_ticker = mock.Mock()
        snapshot = mock.Mock(
            assets=self._assets(),
            currencies=[CurrencyRate("NPR", "Nepalese Rupee", "Rs", rate=1.0)],
            rates={"usd": 1.0, "nzd": 1.6, "npr": 133.0},
            coin_currency="usd",
            exchange_currency="NZD",
        )

        widget._sync_snapshot(snapshot)

        self.assertEqual(widget._selected_symbol, "NZD")
        self.assertIn("NZD", [currency.code for currency in widget._currencies])

    def test_scroll_wraps_without_persisting_selection(self):
        widget = MarketsWidget.__new__(MarketsWidget)
        widget.config = {}
        widget._assets = self._assets()
        widget._currencies = []
        widget._selected_symbol = "BTC"
        widget._update_ticker = mock.Mock()

        widget._scroll_selection(1)
        self.assertEqual(widget._selected_symbol, "ETH")

        widget._scroll_selection(1)
        widget._scroll_selection(1)
        self.assertEqual(widget._selected_symbol, "BTC")

        self.assertEqual(widget.config, {})

    def test_scroll_includes_currencies(self):
        widget = MarketsWidget.__new__(MarketsWidget)
        widget.config = {}
        widget._assets = self._assets()[:2]
        widget._currencies = [CurrencyRate("EUR", "Euro", "€")]
        widget._selected_symbol = "BTC"
        widget._update_ticker = mock.Mock()

        widget._scroll_selection(1)
        self.assertEqual(widget._selected_symbol, "ETH")

        widget._scroll_selection(1)
        self.assertEqual(widget._selected_symbol, "EUR")

        widget._scroll_selection(1)
        self.assertEqual(widget._selected_symbol, "BTC")

    def test_ticker_compares_asset_against_label_currency(self):
        widget = MarketsWidget.__new__(MarketsWidget)
        widget._assets = self._assets()
        widget._assets[0].base_usd_price = 100
        widget._assets[0].price = 92
        widget._assets[0].change_24h = 2.5
        widget._rates = {"usd": 1.0, "eur": 0.92, "nzd": 1.6}
        widget._coin_currency = "eur"
        widget._label_currency = "nzd"
        widget._selected_symbol = "BTC"
        widget._label = mock.Mock()
        widget.label_format = "{symbol} {price} {change}"
        widget.tooltips_enabled = False
        widget.config = {"tooltip": False}

        widget._update_ticker()

        widget._label.set_label.assert_called_once_with("BTC NZ$160.00 +2.50%")
        widget._label.add_style_class.assert_called_once_with("up")

    def test_ticker_shows_selected_currency(self):
        widget = MarketsWidget.__new__(MarketsWidget)
        widget._assets = self._assets()
        widget._currencies = [CurrencyRate("EUR", "Euro", "€", change_24h=1.5)]
        widget._rates = {"usd": 1.0, "eur": 0.92}
        widget._coin_currency = "usd"
        widget._label_currency = "usd"
        widget._selected_symbol = "EUR"
        widget._label = mock.Mock()
        widget.label_format = "{symbol} {price} {change}"
        widget.tooltips_enabled = False
        widget.config = {"tooltip": False}

        widget._update_ticker()

        widget._label.set_label.assert_called_once_with("EUR $1.09 +1.50%")
        widget._label.add_style_class.assert_called_once_with("up")

    def test_empty_market_scroll_is_safe(self):
        widget = MarketsWidget.__new__(MarketsWidget)
        widget._assets = []
        widget._currencies = []
        widget._selected_symbol = "BTC"
        widget._update_ticker = mock.Mock()

        self.assertFalse(widget._scroll_selection(1))
        self.assertEqual(widget._selected_symbol, "BTC")

    def test_destroy_disconnects_service_updates(self):
        widget = MarketsWidget.__new__(MarketsWidget)
        widget._service = mock.Mock()
        widget._service_handler = 101
        widget._destroy_handler = 202

        with mock.patch("widgets.markets.safe_disconnect") as safe_disconnect:
            widget._on_destroy()

        safe_disconnect.assert_any_call(widget._service, 101)
        safe_disconnect.assert_any_call(widget, 202)
        widget._service.stop.assert_not_called()

    def test_ticker_single_label_shows_selected_asset(self):
        widget = MarketsWidget.__new__(MarketsWidget)
        widget._assets = self._assets()
        widget._assets[1].price = 100
        widget._assets[1].change_24h = 2.5
        widget._coin_currency = "usd"
        widget._label_currency = "usd"
        widget._selected_symbol = "ETH"
        widget._label = mock.Mock()
        widget.label_format = "{symbol} {price} {change}"
        widget.tooltips_enabled = False
        widget.config = {"tooltip": False}

        widget._update_ticker()

        widget._label.set_label.assert_called_once_with("ETH $100.00 +2.50%")
        widget._label.add_style_class.assert_called_once_with("up")

    def test_ticker_uses_custom_label_format(self):
        widget = MarketsWidget.__new__(MarketsWidget)
        widget._assets = self._assets()
        widget._assets[1].price = 100
        widget._assets[1].change_24h = 2.5
        widget._coin_currency = "usd"
        widget._label_currency = "usd"
        widget._selected_symbol = "ETH"
        widget._label = mock.Mock()
        widget.label_format = "{name}: {price}"
        widget.tooltips_enabled = False
        widget.config = {"tooltip": False}

        widget._update_ticker()

        widget._label.set_label.assert_called_once_with("Ethereum: $100.00")

    def test_ticker_empty_assets_resets_label_after_previous_selection(self):
        widget = MarketsWidget.__new__(MarketsWidget)
        widget._assets = self._assets()
        widget._currencies = []
        widget._coin_currency = "usd"
        widget._label_currency = "usd"
        widget._selected_symbol = "BTC"
        widget._label = mock.Mock()
        widget.label_format = "{symbol} {price} {change}"
        widget.tooltips_enabled = False
        widget.config = {"tooltip": False}

        widget._update_ticker()
        widget._assets = []
        widget._update_ticker()

        self.assertEqual(
            widget._label.set_label.call_args_list[-1],
            mock.call("BTC -- --"),
        )

    def test_service_starts_once_when_ensured(self):
        widget = MarketsWidget.__new__(MarketsWidget)
        widget._service = None
        widget._service_handler = None
        widget._menu = None
        widget._assets = []
        widget._currencies = []
        widget._coin_currency = "usd"
        widget._label_currency = "usd"
        widget._selected_symbol = "BTC"
        widget._label = mock.Mock()
        widget.label_format = "{symbol} {price} {change}"
        widget.tooltips_enabled = False
        widget.config = {"tooltip": False}
        service = mock.Mock()

        with mock.patch(
            "widgets.markets.get_markets_service", return_value=service
        ) as getter:
            widget._ensure_service()
            widget._ensure_service()

        getter.assert_called_once_with()
        service.configure.assert_called_once_with(widget.config)
        self.assertIs(widget._service, service)


class MarketsMenuBehaviorTest(unittest.TestCase):
    """Dashboard logic behavior without GTK rendering."""

    def _assets(self):
        return [
            MarketAsset("bitcoin", "BTC", "Bitcoin", "currency-bitcoin"),
            MarketAsset("ethereum", "ETH", "Ethereum", "currency-ethereum"),
            MarketAsset("dogecoin", "DOGE", "Dogecoin", "currency-dogecoin"),
        ]

    def test_search_matches_symbol_and_name_case_insensitively(self):
        menu = MarketsMenu.__new__(MarketsMenu)

        by_symbol = menu._filter_assets(self._assets(), "eth")
        by_name = menu._filter_assets(self._assets(), "DOGECOIN")

        self.assertEqual([asset.symbol for asset in by_symbol], ["ETH"])
        self.assertEqual([asset.symbol for asset in by_name], ["DOGE"])

    def test_currency_filter_matches_code_and_name_case_insensitively(self):
        menu = MarketsMenu.__new__(MarketsMenu)
        currencies = [
            CurrencyRate("EUR", "Euro", "€"),
            CurrencyRate("GBP", "British Pound", "£"),
            CurrencyRate("JPY", "Japanese Yen", "¥"),
            CurrencyRate("NPR", "Nepalese Rupee", "Rs"),
            CurrencyRate("NZD", "New Zealand Dollar", "NZ$"),
        ]

        by_code = menu._filter_currencies(currencies, "gbp")
        by_name = menu._filter_currencies(currencies, "JAPANESE")
        by_nzd = menu._filter_currencies(currencies, "nzd")
        by_npr = menu._filter_currencies(currencies, "nepalese")

        self.assertEqual([item.code for item in by_code], ["GBP"])
        self.assertEqual([item.code for item in by_name], ["JPY"])
        self.assertEqual([item.code for item in by_nzd], ["NZD"])
        self.assertEqual([item.code for item in by_npr], ["NPR"])

    def test_currency_picker_selection_closes_list_and_notifies(self):
        from widgets.markets import CurrencyPicker

        picker = CurrencyPicker.__new__(CurrencyPicker)
        picker._selected = "USD"
        picker._on_changed = mock.Mock()
        picker.button = mock.Mock()
        picker.list = mock.Mock()
        picker._items = {
            "USD": mock.Mock(),
            "EUR": mock.Mock(),
        }

        picker._on_item_clicked(None, "EUR")

        picker.list.hide.assert_called_once_with()
        picker._on_changed.assert_called_once_with("EUR")
        self.assertEqual(picker.get_selected(), "EUR")
        picker.button.set_label.assert_called_with("EUR ▾")
        picker._items["EUR"].add_style_class.assert_called_once_with("selected")
        picker._items["USD"].remove_style_class.assert_called_once_with("selected")

    def test_currency_refresh_and_tab_actions_delegate(self):
        menu = MarketsMenu.__new__(MarketsMenu)
        menu._service = mock.Mock()
        menu.stack = mock.Mock()
        menu.coins_tab_button = mock.Mock()
        menu.currency_tab_button = mock.Mock()
        menu.scan_button = mock.Mock()
        menu.coin_currency_picker = mock.Mock()
        menu.exchange_currency_picker = mock.Mock()
        menu.render = mock.Mock()

        menu._on_coin_currency_selected("EUR")
        menu._on_exchange_currency_selected("NPR")
        menu._on_refresh_clicked()
        menu._set_tab("currency")

        menu._service.set_coin_currency.assert_called_once_with("eur")
        menu._service.set_exchange_currency.assert_called_once_with("NPR")
        menu._service.refresh.assert_called_once_with()
        menu.scan_button.play_animation.assert_called_once_with()
        menu.stack.set_visible_child_name.assert_called_once_with("currency")
        menu.coin_currency_picker.close.assert_called_once_with()
        menu.exchange_currency_picker.close.assert_called_once_with()
        menu.currency_tab_button.add_style_class.assert_called_once_with("active")
        menu.coins_tab_button.remove_style_class.assert_called_once_with("active")


if __name__ == "__main__":
    unittest.main()
