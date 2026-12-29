import unittest
from unittest import mock

from services.markets import MarketAsset
from widgets.markets import MarketsMenu, MarketsWidget


class _Entry:
    def __init__(self, value: str = ""):
        self._value = value

    def get_text(self):
        return self._value

    def set_text(self, value):
        self._value = value


class MarketsWidgetBehaviorTest(unittest.TestCase):
    """Markets widget behavior without requiring a display."""

    def _assets(self):
        return [
            MarketAsset("bitcoin", "BTC", "Bitcoin", "currency-bitcoin"),
            MarketAsset("ethereum", "ETH", "Ethereum", "currency-ethereum"),
            MarketAsset("solana", "SOL", "Solana", "currency-solana"),
        ]

    def test_scroll_wraps_without_persisting_selection(self):
        widget = MarketsWidget.__new__(MarketsWidget)
        widget.config = {"widget_coin": "BTC"}
        widget._assets = self._assets()
        widget._selected_symbol = "BTC"
        widget._update_ticker = mock.Mock()

        widget._scroll_selection(1)
        self.assertEqual(widget._selected_symbol, "ETH")

        widget._scroll_selection(1)
        widget._scroll_selection(1)
        self.assertEqual(widget._selected_symbol, "BTC")

        self.assertEqual(widget.config["widget_coin"], "BTC")

    def test_empty_market_scroll_is_safe(self):
        widget = MarketsWidget.__new__(MarketsWidget)
        widget._assets = []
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

    def test_ticker_glyph_follows_selected_asset(self):
        widget = MarketsWidget.__new__(MarketsWidget)
        widget._assets = self._assets()
        widget._currency = "usd"
        widget._selected_symbol = "ETH"
        widget._ticker_icon_size = 14
        widget._icon = mock.Mock()
        widget._symbol_label = mock.Mock()
        widget._price_label = mock.Mock()
        widget._change_label = mock.Mock()
        widget.tooltips_enabled = False
        widget.config = {"tooltip": False}

        widget._update_ticker()

        widget._icon.set_from_icon_name.assert_called_once_with("currency-ethereum", 14)

    def test_ticker_empty_assets_resets_icon_after_previous_selection(self):
        widget = MarketsWidget.__new__(MarketsWidget)
        widget._assets = self._assets()
        widget._currency = "usd"
        widget._selected_symbol = "BTC"
        widget._ticker_icon_size = 14
        widget._icon = mock.Mock()
        widget._symbol_label = mock.Mock()
        widget._price_label = mock.Mock()
        widget._change_label = mock.Mock()
        widget.tooltips_enabled = False
        widget.config = {"tooltip": False}

        widget._update_ticker()
        widget._assets = []
        widget._update_ticker()

        widget._icon.set_from_icon_name.assert_has_calls(
            [
                mock.call("currency-bitcoin", 14),
                mock.call("image-missing", 14),
            ]
        )
        self.assertEqual(
            widget._symbol_label.set_label.call_args_list[-1],
            mock.call("--"),
        )
        self.assertEqual(
            widget._price_label.set_label.call_args_list[-1],
            mock.call("--"),
        )
        self.assertEqual(
            widget._change_label.set_label.call_args_list[-1],
            mock.call("--"),
        )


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

    def test_currency_refresh_wallet_and_alert_actions_delegate_to_service(self):
        menu = MarketsMenu.__new__(MarketsMenu)
        menu._service = mock.Mock()
        menu._service.add_wallet.return_value = (True, None)
        menu._service.toggle_notifications.return_value = True
        menu.wallet_address = _Entry("0x" + "a" * 40)
        menu.wallet_label = _Entry("Main")
        menu._set_wallet_message = mock.Mock()
        menu._refresh_wallet_rows = mock.Mock()
        menu.render = mock.Mock()

        menu._on_currency_selected("eur")
        menu._on_refresh_clicked()
        menu._on_add_wallet_clicked()
        menu._on_alert_toggle_clicked()

        menu._service.set_currency.assert_called_once_with("eur")
        menu._service.refresh.assert_called_once_with()
        menu._service.add_wallet.assert_called_once_with("0x" + "a" * 40, "Main")
        menu._service.toggle_notifications.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
