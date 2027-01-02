from collections.abc import Callable

from fabric.utils import Gdk, Gtk, bulk_connect
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.centerbox import CenterBox
from fabric.widgets.entry import Entry
from fabric.widgets.image import Image
from fabric.widgets.label import Label
from fabric.widgets.overlay import Overlay
from fabric.widgets.scrolledwindow import ScrolledWindow
from fabric.widgets.stack import Stack

from services import get_markets_service
from services.markets import (
    COIN_CURRENCIES,
    CURRENCY_RATES,
    EXCHANGE_CURRENCIES,
    USD_CURRENCY,
    CurrencyRate,
    MarketAsset,
    format_change,
    format_price,
    format_rate,
)
from shared.buttons import ScanButton
from shared.click_action import button_slot, dispatch_dropdown
from shared.graph import Graph
from shared.mixins import PopoverContentMixin, PopoverMixin
from shared.widget_container import ButtonWidget, format_panel_label
from utils.functions import get_defaults, safe_disconnect
from utils.i18n import _

_MARKETS_DEFAULTS = get_defaults("widgets.markets", {})
_CURRENCY_METADATA = {
    code: (code, name, symbol) for code, name, symbol in (*CURRENCY_RATES, USD_CURRENCY)
}


def _configured_symbol(config: dict | None) -> str:
    value = (config or {}).get("symbol", _MARKETS_DEFAULTS.get("symbol", "BTC"))
    return str(value or "BTC").upper()


def _scroll_sign(event) -> int:
    direction = event.direction
    if direction == Gdk.ScrollDirection.UP:
        return -1
    if direction == Gdk.ScrollDirection.DOWN:
        return 1
    ok, _dx, dy = event.get_scroll_deltas()
    if ok and dy:
        return 1 if dy > 0 else -1
    if getattr(event, "delta_y", 0):
        return 1 if event.delta_y > 0 else -1
    return 0


class CurrencyPicker(Box):
    """Button that exposes a list widget for the parent tab overlay to show."""

    def __init__(
        self,
        name: str,
        codes: tuple[str, ...] | list[str],
        on_changed: Callable[[str], None],
        *,
        tooltip_text: str | None = None,
        **kwargs,
    ):
        super().__init__(name=name, orientation="v", spacing=4, **kwargs)
        self._on_changed = on_changed
        self._selected = ""
        self._items: dict[str, Button] = {}

        self.button = Button(
            name=f"{name}-button",
            style_classes=["markets-picker-button"],
            tooltip_text=tooltip_text,
            h_align="start",
        )
        self.button.connect("clicked", self._toggle)
        self.add(self.button)

        items = Box(
            name=f"{name}-items",
            orientation="v",
            spacing=2,
            h_expand=True,
        )
        for code in codes:
            item = Button(
                label=code,
                name=f"{name}-item",
                style_classes=["markets-picker-item"],
                h_align="fill",
            )
            item.connect("clicked", self._on_item_clicked, code)
            self._items[code] = item
            items.add(item)

        self.list = ScrolledWindow(
            name=f"{name}-list",
            style_classes=["markets-picker-list"],
            child=items,
            min_content_size=(96, -1),
            max_content_size=(160, 220),
            h_scrollbar_policy="automatic",
            v_scrollbar_policy="automatic",
            h_align="end",
            v_align="start",
        )
        self.list.set_no_show_all(True)
        self.list.hide()
        self.show_all()

    def get_selected(self) -> str:
        return self._selected

    def set_selected(self, code: str) -> None:
        code = str(code).upper()
        if code not in self._items:
            return
        self._selected = code
        self.button.set_label(f"{code} ▾")
        for item_code, item in self._items.items():
            if item_code == code:
                item.add_style_class("selected")
            else:
                item.remove_style_class("selected")

    def _toggle(self, *_args) -> None:
        if self.list.get_visible():
            self.close()
        else:
            self.list.set_no_show_all(False)
            self.list.show_all()

    def close(self) -> None:
        self.list.hide()
        self.list.set_no_show_all(True)

    def _on_item_clicked(self, _button, code: str) -> None:
        self.close()
        if code == self._selected:
            return
        self.set_selected(code)
        self._on_changed(code)


class MarketsMenu(PopoverContentMixin, Box):
    """markets dashboard attached to the bar widget."""

    def __init__(
        self,
        parent=None,
        *,
        service=None,
        config: dict | None = None,
        selected_symbol_provider: Callable[[], str] | None = None,
        **kwargs,
    ):
        super().__init__(
            name="markets-menu",
            orientation="v",
            spacing=8,
            h_expand=True,
            v_expand=True,
            **kwargs,
        )
        self.set_size_request(480, 560)
        self._parent = parent
        self._service = service or get_markets_service()
        self._config = config if isinstance(config, dict) else {}
        self._selected_symbol_provider = selected_symbol_provider or (
            lambda: _configured_symbol(self._config)
        )
        self._query = ""
        self._currency_query = ""

        self._build_header()
        self._build_tab_switcher()
        self._build_stack()
        self._build_footer()

        self._service_handler = self._service.connect(
            "updated", self._on_service_updated
        )
        self._destroy_handler = self.connect("destroy", self._on_destroy)
        self.render()

    def _build_header(self) -> None:
        header = Box(name="markets-header", orientation="h", spacing=8, h_expand=True)
        header.add(
            Label(
                label="Markets",
                name="markets-title",
                style_classes=["markets-title"],
                h_expand=True,
                h_align="start",
            )
        )
        self.scan_button = ScanButton(
            h_align="end",
            v_align="center",
            size=16,
            on_clicked=self._on_refresh_clicked,
        )
        header.add(self.scan_button)
        self.add(header)

    def _build_tab_switcher(self) -> None:
        tabs = Box(name="markets-tabs", orientation="h", spacing=6)
        self.coins_tab_button = Button(
            label=_("widget.markets.coins_tab"),
            style_classes=["markets-tab"],
        )
        self.currency_tab_button = Button(
            label=_("widget.markets.currency_tab"),
            style_classes=["markets-tab", "active"],
        )
        self.coins_tab_button.connect("clicked", lambda *_: self._set_tab("coins"))
        self.currency_tab_button.connect(
            "clicked", lambda *_: self._set_tab("currency")
        )
        tabs.add(self.currency_tab_button)
        tabs.add(self.coins_tab_button)
        self.add(tabs)

    def _build_stack(self) -> None:
        self.stack = Stack(name="markets-stack", h_expand=True, v_expand=True)
        self.stack.add_named(self._build_coins_tab(), "coins")
        self.stack.add_named(self._build_currency_tab(), "currency")
        self.stack.set_visible_child_name("currency")
        self.add(self.stack)

    def _build_coins_tab(self) -> Overlay:
        tab = Box(
            name="markets-coins-content",
            orientation="v",
            spacing=8,
            h_expand=True,
        )

        controls = Box(
            name="markets-coins-controls",
            orientation="h",
            spacing=8,
            h_expand=True,
        )
        self.coin_base_label = Label(
            label=_("widget.markets.exchange_base", base="USD"),
            style_classes=["markets-empty"],
            h_align="start",
            h_expand=True,
        )
        controls.add(self.coin_base_label)
        self.coin_currency_picker = CurrencyPicker(
            "markets-coin-currency",
            [code.upper() for code in COIN_CURRENCIES],
            self._on_coin_currency_selected,
            tooltip_text=_("widget.markets.coin_currency"),
            valign=Gtk.Align.CENTER,
        )
        self.coin_currency_picker.set_selected("USD")
        controls.add(self.coin_currency_picker)
        tab.add(controls)

        self.search_entry = Entry(
            name="markets-search",
            placeholder_text=_("widget.markets.search_placeholder"),
            h_expand=True,
        )
        self.search_entry.connect("changed", self._on_search_changed)
        tab.add(self.search_entry)

        self.market_rows = Box(
            name="markets-coin-rows",
            orientation="v",
            spacing=6,
            h_expand=True,
            v_expand=True,
        )
        tab.add(
            ScrolledWindow(
                name="markets-coin-scroll",
                child=self.market_rows,
                min_content_size=(460, 300),
                max_content_size=(460, 360),
                h_scrollbar_policy="never",
                v_scrollbar_policy="automatic",
                h_expand=True,
                v_expand=True,
            )
        )
        overlay = Overlay(
            name="markets-coins-tab",
            child=tab,
            h_expand=True,
            v_expand=True,
        )
        self.coin_currency_picker.list.set_margin_top(40)
        overlay.add_overlay(self.coin_currency_picker.list)
        return overlay

    def _build_currency_tab(self) -> Overlay:
        tab = Box(
            name="markets-currency-content",
            orientation="v",
            spacing=8,
            h_expand=True,
        )
        base_row = Box(
            name="markets-base-row",
            orientation="h",
            spacing=8,
            h_expand=True,
        )
        self.exchange_base_label = Label(
            label=_("widget.markets.exchange_base", base="USD"),
            style_classes=["markets-empty"],
            h_align="start",
            h_expand=True,
        )
        base_row.add(self.exchange_base_label)
        self.exchange_currency_picker = CurrencyPicker(
            "markets-exchange-currency",
            EXCHANGE_CURRENCIES,
            self._on_exchange_currency_selected,
            valign=Gtk.Align.CENTER,
        )
        self.exchange_currency_picker.set_selected("USD")
        base_row.add(self.exchange_currency_picker)
        tab.add(base_row)

        self.currency_search_entry = Entry(
            name="markets-currency-search",
            placeholder_text=_("widget.markets.currency_search_placeholder"),
            h_expand=True,
        )
        self.currency_search_entry.connect("changed", self._on_currency_search_changed)
        tab.add(self.currency_search_entry)

        self.currency_rows = Box(
            name="markets-currency-rows",
            orientation="v",
            spacing=6,
            h_expand=True,
            v_expand=True,
        )
        tab.add(
            ScrolledWindow(
                name="markets-currency-scroll",
                child=self.currency_rows,
                min_content_size=(460, 270),
                max_content_size=(460, 330),
                h_scrollbar_policy="never",
                v_scrollbar_policy="automatic",
                h_expand=True,
                v_expand=True,
            )
        )
        overlay = Overlay(
            name="markets-currency-tab",
            child=tab,
            h_expand=True,
            v_expand=True,
        )
        self.exchange_currency_picker.list.set_margin_top(38)
        overlay.add_overlay(self.exchange_currency_picker.list)
        return overlay

    def _build_footer(self) -> None:
        self.footer = Label(
            label=_("widget.markets.last_updated", time="--"),
            name="markets-footer",
            style_classes=["markets-footer"],
            h_align="start",
        )
        self.add(self.footer)

    def _set_tab(self, tab_name: str) -> None:
        if tab_name == "market":
            tab_name = "coins"
        self.coin_currency_picker.close()
        self.exchange_currency_picker.close()
        self.stack.set_visible_child_name(tab_name)
        if tab_name == "coins":
            self.coins_tab_button.add_style_class("active")
            self.currency_tab_button.remove_style_class("active")
        else:
            self.currency_tab_button.add_style_class("active")
            self.coins_tab_button.remove_style_class("active")

    def _on_service_updated(self, *_args):
        scan_button = getattr(self, "scan_button", None)
        if scan_button and not self._service.snapshot.is_updating:
            scan_button.stop_animation()
        self.render()

    def _on_destroy(self, *_args):
        safe_disconnect(self._service, getattr(self, "_service_handler", None))
        safe_disconnect(self, getattr(self, "_destroy_handler", None))

    def _on_search_changed(self, entry):
        self._query = entry.get_text()
        self.render()

    def _on_currency_search_changed(self, entry):
        self._currency_query = entry.get_text()
        self.render()

    def _on_coin_currency_selected(self, coin_currency: str) -> None:
        self._service.set_coin_currency(str(coin_currency).lower())
        self.render()

    def _on_exchange_currency_selected(self, exchange_currency: str) -> None:
        self._service.set_exchange_currency(str(exchange_currency).upper())
        self.render()

    def _on_refresh_clicked(self, *_args):
        scan_button = getattr(self, "scan_button", None)
        if scan_button:
            scan_button.play_animation()
        self._service.refresh()

    @staticmethod
    def _filter_assets(assets: list[MarketAsset], query: str) -> list[MarketAsset]:
        needle = str(query or "").strip().lower()
        if not needle:
            return list(assets)
        return [
            asset
            for asset in assets
            if needle in asset.symbol.lower() or needle in asset.name.lower()
        ]

    @staticmethod
    def _filter_currencies(
        currencies: list[CurrencyRate], query: str
    ) -> list[CurrencyRate]:
        needle = str(query or "").strip().lower()
        if not needle:
            return list(currencies)
        return [
            currency
            for currency in currencies
            if needle in currency.code.lower() or needle in currency.name.lower()
        ]

    def _refresh_market_rows(
        self,
        assets: list[MarketAsset],
        currency: str,
        selected_symbol: str,
    ) -> None:
        rows = [
            self._build_asset_row(asset, currency, selected_symbol) for asset in assets
        ]
        if not rows:
            rows = [
                Label(
                    label=_("widget.markets.no_results"),
                    style_classes=["markets-empty"],
                    h_align="start",
                )
            ]
        self.market_rows.children = rows

    def _graph(self, values: list[float] | None, change: float | None = None) -> Graph:
        classes = ["graph", "markets-card-graph"]
        if change is not None:
            if change > 0:
                classes.append("up")
            elif change < 0:
                classes.append("down")
        return Graph(
            data=list(values or [0.5] * 4),
            min_value=0,
            max_value=1,
            line_width=1.6,
            fill=True,
            smooth=True,
            dynamic=False,
            size=(112, 28),
            style_classes=classes,
            paint_readout=False,
        )

    @staticmethod
    def _change_label(change: float | None) -> Label:
        label = Label(
            label=format_change(change),
            style_classes=["markets-card-change"],
            h_align="end",
        )
        if change is not None:
            if change > 0:
                label.add_style_class("up")
            elif change < 0:
                label.add_style_class("down")
        return label

    def _build_asset_row(
        self,
        asset: MarketAsset,
        currency: str,
        selected_symbol: str,
    ) -> CenterBox:
        labels = Box(
            name="markets-card-labels",
            orientation="h",
            spacing=6,
            h_expand=False,
            v_align="center",
        )
        labels.add(
            Image(
                icon_name=asset.glyph,
                icon_size=18,
                name="markets-card-icon",
                style_classes=["markets-card-icon"],
                v_align="center",
            )
        )
        labels.add(
            Label(
                label=asset.symbol,
                style_classes=["markets-card-symbol"],
                h_align="start",
                v_align="center",
            )
        )
        name = Label(
            label=asset.name,
            style_classes=["markets-card-name"],
            h_align="start",
            v_align="center",
        )
        name.set_ellipsize(3)
        labels.add(name)

        right = Box(orientation="v", spacing=1, h_align="end")
        right.set_size_request(80, -1)
        right.add(
            Label(
                label=format_price(asset.price, currency),
                style_classes=["markets-card-price"],
                h_align="end",
            )
        )
        right.add(self._change_label(asset.change_24h))

        end = Box(orientation="h", spacing=10, v_align="center")
        end.add(self._graph(asset.graph_values, asset.change_24h))
        end.add(right)

        row = CenterBox(
            name="markets-card",
            orientation="h",
            style_classes=["markets-card"],
            h_expand=True,
            start_children=[labels],
            end_children=[end],
        )
        if asset.symbol == selected_symbol:
            row.add_style_class("selected")
        return row

    def _refresh_currency_rows(self, currencies: list[CurrencyRate]) -> None:
        rows = [self._build_currency_row(currency) for currency in currencies]
        if not rows:
            rows = [
                Label(
                    label=_("widget.markets.no_currency_results"),
                    style_classes=["markets-empty"],
                    h_align="start",
                )
            ]
        self.currency_rows.children = rows

    def _build_currency_row(self, currency: CurrencyRate) -> CenterBox:
        labels = Box(
            name="markets-card-labels",
            orientation="h",
            spacing=6,
            h_expand=False,
            v_align="center",
        )
        labels.add(
            Label(
                label=currency.code,
                style_classes=["markets-currency-glyph"],
                h_align="start",
                v_align="center",
            )
        )
        name = Label(
            label=currency.name,
            style_classes=["markets-card-name"],
            h_align="start",
            v_align="center",
        )
        name.set_ellipsize(3)
        labels.add(name)

        right = Box(orientation="v", spacing=1, h_align="end")
        right.set_size_request(80, -1)
        right.add(
            Label(
                label=format_rate(currency.rate),
                style_classes=["markets-card-price"],
                h_align="end",
            )
        )
        right.add(self._change_label(currency.change_24h))

        end = Box(orientation="h", spacing=10, v_align="center")
        end.add(self._graph(currency.graph_values, currency.change_24h))
        end.add(right)

        return CenterBox(
            name="markets-currency-card",
            orientation="h",
            style_classes=["markets-card"],
            h_expand=True,
            start_children=[labels],
            end_children=[end],
        )

    def render(self, snapshot=None) -> None:
        snapshot = snapshot or self._service.snapshot
        selected_symbol = str(self._selected_symbol_provider() or "BTC").upper()

        filtered = self._filter_assets(snapshot.assets, self._query)
        self._refresh_market_rows(filtered, snapshot.coin_currency, selected_symbol)
        filtered_currencies = self._filter_currencies(
            snapshot.currencies, self._currency_query
        )
        self._refresh_currency_rows(filtered_currencies)

        coin_currency = str(snapshot.coin_currency).upper()
        self.coin_base_label.set_label(
            _("widget.markets.exchange_base", base=coin_currency)
        )
        self.coin_currency_picker.set_selected(coin_currency)
        exchange_currency = str(snapshot.exchange_currency or "USD").upper()
        self.exchange_base_label.set_label(
            _("widget.markets.exchange_base", base=exchange_currency)
        )
        self.exchange_currency_picker.set_selected(exchange_currency)
        self.footer.set_label(
            _("widget.markets.last_updated", time=snapshot.last_updated)
        )


class DashboardButton(Button, PopoverMixin):
    """Reusable dashboard opener for modules outside the bar widget."""

    def __init__(
        self,
        *,
        service=None,
        config: dict | None = None,
        selected_symbol_provider: Callable[[], str] | None = None,
        **kwargs,
    ):
        super().__init__(
            name="markets-dashboard-button",
            style_classes=["markets-dashboard-button"],
            **kwargs,
        )
        self.config = config if isinstance(config, dict) else {}
        self._service = service or get_markets_service()
        self._selected_symbol_provider = selected_symbol_provider or (
            lambda: _configured_symbol(self.config)
        )
        self._menu: MarketsMenu | None = None

        self.add(
            Label(
                label=_("widget.markets.dashboard"),
                style_classes=["markets-dashboard-button-label"],
            )
        )
        self.setup_popover(self._make_popover, connect_clicked=False)
        self._press_handler = self.connect("button-press-event", self._on_button_press)
        self._service_handler = self._service.connect(
            "updated", self._on_service_updated
        )
        self._destroy_handler = self.connect("destroy", self._on_destroy)

    def _make_popover(self) -> MarketsMenu:
        self._menu = MarketsMenu(
            parent=self,
            service=self._service,
            config=self.config,
            selected_symbol_provider=self._selected_symbol_provider,
        )
        return self._menu

    def _on_button_press(self, _, event) -> bool:
        slot = button_slot(event)
        if slot and dispatch_dropdown(self, slot):
            return True
        if slot == "left_click":
            self.show_popover()
            return True
        return False

    def _on_service_updated(self, *_args):
        if self._menu:
            self._menu.render()

    def _on_destroy(self, *_args):
        safe_disconnect(self._service, getattr(self, "_service_handler", None))
        safe_disconnect(self, getattr(self, "_press_handler", None))
        safe_disconnect(self, getattr(self, "_destroy_handler", None))


class MarketsWidget(ButtonWidget, PopoverMixin):
    """Panel ticker and attached dashboard for the markets feature."""

    def __init__(self, **kwargs):
        super().__init__(name="markets", **kwargs)
        self._service = None
        self._service_handler = None
        self._menu: MarketsMenu | None = None
        self._assets: list[MarketAsset] = []
        self._currencies: list[CurrencyRate] = []
        self._rates: dict[str, float] = {}
        self._coin_currency = str(
            self.config.get(
                "coin_currency",
                _MARKETS_DEFAULTS.get("coin_currency", "usd"),
            )
        ).lower()
        self._label_currency = str(
            self.config.get(
                "label_currency",
                _MARKETS_DEFAULTS.get("label_currency", "usd"),
            )
        ).lower()
        self.label_format = self.config.get(
            "label_format",
            _MARKETS_DEFAULTS.get("label_format", "{symbol} {price} {change}"),
        )
        self._selected_symbol = _configured_symbol(self.config)

        self._label = Label(style_classes=["panel-text", "markets-pill"])
        self.container_box.add(self._label)

        self._hovered = False
        self._hover_color = "#000000"
        self._label_text = ""

        bulk_connect(
            self,
            {
                "enter-notify-event": self._on_hover_enter,
                "leave-notify-event": self._on_hover_leave,
            },
        )

        self.set_tooltip_if_enabled(
            _("widget.markets.tooltip"),
            default=self.config.get("tooltip", _MARKETS_DEFAULTS.get("tooltip", True)),
        )
        self._ensure_service()

        self.setup_popover(self._make_popover, connect_clicked=False)
        self._press_handler = self.connect("button-press-event", self._on_button_press)
        self._scroll_handler = self.connect("scroll-event", self._on_scroll)
        self._destroy_handler = self.connect("destroy", self._on_destroy)

    def _ensure_service(self):
        if self._service is None:
            self._service = get_markets_service()
            self._service_handler = self._service.connect(
                "updated", self._on_service_updated
            )
            self._service.configure(self.config)
        return self._service

    def _make_popover(self) -> MarketsMenu:
        service = self._ensure_service()
        self._menu = MarketsMenu(
            parent=self,
            service=service,
            config=self.config,
            selected_symbol_provider=lambda: self._selected_symbol,
        )
        return self._menu

    def _selected_asset(self) -> MarketAsset | None:
        return next(
            (a for a in self._assets if a.symbol == self._selected_symbol), None
        )

    def _selected_currency(self) -> CurrencyRate | None:
        return next(
            (c for c in self._currencies if c.code == self._selected_symbol), None
        )

    def _scroll_symbols(self) -> list[str]:
        symbols = [asset.symbol for asset in self._assets]
        symbols.extend(
            currency.code
            for currency in self._currencies
            if currency.code not in symbols
        )
        return symbols

    def _label_price(self, asset: MarketAsset) -> str:
        if self._label_currency == self._coin_currency:
            return format_price(asset.price, self._label_currency)
        rate = self._rates.get(self._label_currency)
        if asset.base_usd_price is not None and rate:
            return format_price(asset.base_usd_price * rate, self._label_currency)
        return format_price(None, self._label_currency)

    def _label_currency_price(self, code: str) -> str:
        rate = self._rates.get(code.lower())
        display_rate = self._rates.get(self._label_currency)
        if rate and display_rate and rate > 0:
            return format_price(display_rate / rate, self._label_currency)
        return format_price(None, self._label_currency)

    def _sync_snapshot(self, snapshot) -> None:
        self._assets = list(snapshot.assets)
        currencies = list(snapshot.currencies)
        existing = {currency.code for currency in currencies}
        exchange_currency = str(snapshot.exchange_currency or "USD").upper()
        currencies.extend(
            CurrencyRate(*_CURRENCY_METADATA[code])
            for code in dict.fromkeys((exchange_currency, USD_CURRENCY[0]))
            if code not in existing and code in _CURRENCY_METADATA
        )
        self._currencies = currencies
        self._rates = dict(snapshot.rates or {})
        self._coin_currency = snapshot.coin_currency
        symbols = self._scroll_symbols()
        if self._selected_symbol not in symbols:
            self._selected_symbol = symbols[0] if symbols else "BTC"
        self._update_ticker()
        if self._menu:
            self._menu.render(snapshot)

    def _update_ticker(self) -> None:
        asset = self._selected_asset()
        currency = self._selected_currency() if asset is None else None
        symbol, name, price, change = self._selected_symbol, "", None, None
        if asset is not None:
            symbol, name, change = asset.symbol, asset.name, asset.change_24h
            price = self._label_price(asset)
        elif currency is not None:
            symbol, name, change = currency.code, currency.name, currency.change_24h
            price = self._label_currency_price(currency.code)
        if price is None:
            price = format_price(None, self._label_currency)

        self._label.remove_style_class("up")
        self._label.remove_style_class("down")
        self._label_text = format_panel_label(
            self.label_format,
            symbol=symbol,
            name=name,
            price=price,
            change=format_change(change),
        )
        self._render_label()

        if change is not None:
            if change > 0:
                self._label.add_style_class("up")
            elif change < 0:
                self._label.add_style_class("down")

        if self.tooltips_enabled and self.config.get("tooltip", True):
            self.set_tooltip_text(
                _("widget.markets.ticker_tooltip", coin=name, symbol=symbol)
            )

    def _render_label(self):
        if getattr(self, "_hovered", False):
            hover_color = getattr(self, "_hover_color", "#000000")
            self._label.set_markup(
                f'<span foreground="{hover_color}">{self._label_text}</span>'
            )
        else:
            self._label.set_label(self._label_text)

    def _on_hover_enter(self, *_args):
        """Switch label color to hover-friendly color."""
        self._hovered = True
        self._render_label()

    def _on_hover_leave(self, *_args):
        """Restore label to default/trend color."""
        self._hovered = False
        self._render_label()

    def _on_service_updated(self, *_args):
        self._sync_snapshot(self._service.snapshot)

    def _on_button_press(self, _, event) -> bool:
        slot = button_slot(event)
        if slot and dispatch_dropdown(self, slot):
            return True
        if slot == "left_click":
            self.show_popover()
            return True
        return False

    def _on_scroll(self, _, event) -> bool:
        step = _scroll_sign(event)
        if step == 0:
            return False
        changed = self._scroll_selection(step)
        if changed and self._menu:
            self._menu.render()
        return changed

    def _scroll_selection(self, step: int) -> bool:
        symbols = self._scroll_symbols()
        if not symbols:
            return False
        try:
            index = symbols.index(self._selected_symbol)
        except ValueError:
            index = 0
        self._selected_symbol = symbols[(index + step) % len(symbols)]
        self._update_ticker()
        return True

    def _on_destroy(self, *_args):
        if self._service is not None:
            safe_disconnect(self._service, getattr(self, "_service_handler", None))
        safe_disconnect(self, getattr(self, "_press_handler", None))
        safe_disconnect(self, getattr(self, "_scroll_handler", None))
        safe_disconnect(self, getattr(self, "_destroy_handler", None))
        self._menu = None
