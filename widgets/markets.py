from __future__ import annotations

from collections.abc import Callable

from fabric.utils import Gdk
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.entry import Entry
from fabric.widgets.image import Image
from fabric.widgets.label import Label
from fabric.widgets.scrolledwindow import ScrolledWindow
from fabric.widgets.stack import Stack

from services import get_markets_service
from services.markets import MarketAsset, WatchedWallet, format_change, format_price
from shared.click_action import button_slot, dispatch_dropdown
from shared.graph import Graph
from shared.mixins import PopoverContentMixin, PopoverMixin
from shared.widget_container import ButtonWidget
from utils.functions import (
    copy_to_clipboard,
    get_defaults,
    safe_disconnect,
    send_notification,
)
from utils.i18n import _

_MARKETS_DEFAULTS = get_defaults("widgets.markets", {})
_CURRENCIES = ("usd", "cny", "eur", "usdt", "usdc")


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


def _currency_symbol(currency: str) -> str:
    return {"cny": "¥", "eur": "€"}.get((currency or "").lower(), "$")


def _format_total(total: float | None, currency: str) -> str:
    if total is None:
        return "--"
    if total == 0:
        return f"{_currency_symbol(currency)}0.00"
    return format_price(total, currency)


class MarketsMenu(PopoverContentMixin, Box):
    """BitDjinn-style markets dashboard attached to the bar widget."""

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
            lambda: str(self._config.get("widget_coin", "BTC")).upper()
        )
        self._query = ""

        self._build_header()
        self._build_tab_switcher()
        self._build_control_row()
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
                label="BitDjinn",
                name="markets-title",
                style_classes=["markets-title"],
                h_expand=True,
                h_align="start",
            )
        )
        header.add(self._icon_button("view-refresh-symbolic", self._on_refresh_clicked))
        header.add(
            self._icon_button("emblem-system-symbolic", self._on_settings_clicked)
        )
        header.add(self._icon_button("window-close-symbolic", self.close))
        self.add(header)

    def _build_tab_switcher(self) -> None:
        tabs = Box(name="markets-tabs", orientation="h", spacing=6)
        self.market_tab_button = Button(
            label=_("widget.markets.market_tab"),
            style_classes=["markets-tab", "active"],
        )
        self.wallets_tab_button = Button(
            label=_("widget.markets.wallets_tab"), style_classes=["markets-tab"]
        )
        self.market_tab_button.connect("clicked", lambda *_: self._set_tab("market"))
        self.wallets_tab_button.connect("clicked", lambda *_: self._set_tab("wallets"))
        tabs.add(self.market_tab_button)
        tabs.add(self.wallets_tab_button)
        self.add(tabs)

    def _build_control_row(self) -> None:
        row = Box(name="markets-controls", orientation="h", spacing=6)
        row.add(
            Label(label=_("widget.markets.currency"), style_classes=["markets-label"])
        )

        self.currency_buttons: dict[str, Button] = {}
        for currency in _CURRENCIES:
            button = Button(
                label=currency.upper(),
                style_classes=["markets-currency-button"],
                tooltip_text=currency.upper(),
            )
            button.connect(
                "clicked",
                lambda *_args, code=currency: self._on_currency_selected(code),
            )
            self.currency_buttons[currency] = button
            row.add(button)

        self.alert_button = Button(
            label=_("widget.markets.alerts_on"),
            style_classes=["markets-toggle-button"],
            h_expand=True,
            h_align="end",
        )
        self.alert_button.connect("clicked", lambda *_: self._on_alert_toggle_clicked())
        row.add(self.alert_button)
        self.add(row)

    def _build_stack(self) -> None:
        self.stack = Stack(name="markets-stack", h_expand=True, v_expand=True)
        self.stack.add_named(self._build_market_tab(), "market")
        self.stack.add_named(self._build_wallets_tab(), "wallets")
        self.stack.set_visible_child_name("market")
        self.add(self.stack)

    def _build_market_tab(self) -> Box:
        tab = Box(name="markets-market-tab", orientation="v", spacing=8, h_expand=True)

        self.search_entry = Entry(
            name="markets-search",
            placeholder_text=_("widget.markets.search_placeholder"),
            h_expand=True,
        )
        self.search_entry.connect("changed", self._on_search_changed)
        tab.add(self.search_entry)

        self.market_rows = Box(
            name="markets-market-rows",
            orientation="v",
            spacing=6,
            h_expand=True,
            v_expand=True,
        )
        tab.add(
            ScrolledWindow(
                name="markets-market-scroll",
                child=self.market_rows,
                min_content_size=(460, 300),
                max_content_size=(460, 360),
                h_scrollbar_policy="never",
                v_scrollbar_policy="automatic",
                h_expand=True,
                v_expand=True,
            )
        )
        return tab

    def _build_wallets_tab(self) -> Box:
        tab = Box(name="markets-wallets-tab", orientation="v", spacing=8, h_expand=True)

        self.wallet_total = Label(
            label=_("widget.markets.total_prefix") + " --",
            name="markets-wallet-total",
            style_classes=["markets-wallet-total"],
            h_align="start",
        )
        tab.add(self.wallet_total)

        form = Box(name="markets-wallet-form", orientation="h", spacing=6)
        self.wallet_address = Entry(
            name="markets-wallet-address",
            placeholder_text=_("widget.markets.wallet_address"),
            h_expand=True,
        )
        self.wallet_label = Entry(
            name="markets-wallet-label",
            placeholder_text=_("widget.markets.wallet_label"),
            h_expand=True,
        )
        add_button = Button(
            label=_("widget.markets.add_wallet"),
            style_classes=["markets-action-button"],
        )
        add_button.connect("clicked", lambda *_: self._on_add_wallet_clicked())
        form.add(self.wallet_address)
        form.add(self.wallet_label)
        form.add(add_button)
        tab.add(form)

        self.wallet_message = Label(
            label="",
            name="markets-wallet-message",
            style_classes=["markets-wallet-message"],
            h_align="start",
        )
        tab.add(self.wallet_message)

        self.wallet_rows = Box(
            name="markets-wallet-rows",
            orientation="v",
            spacing=6,
            h_expand=True,
            v_expand=True,
        )
        tab.add(
            ScrolledWindow(
                name="markets-wallet-scroll",
                child=self.wallet_rows,
                min_content_size=(460, 220),
                max_content_size=(460, 280),
                h_scrollbar_policy="never",
                v_scrollbar_policy="automatic",
                h_expand=True,
                v_expand=True,
            )
        )
        return tab

    def _build_footer(self) -> None:
        self.footer = Label(
            label=_("widget.markets.last_updated", time="--"),
            name="markets-footer",
            style_classes=["markets-footer"],
            h_align="start",
        )
        self.add(self.footer)

    def _icon_button(self, icon_name: str, action: Callable) -> Button:
        button = Button(style_classes=["markets-icon-button"], size=(28, 28))
        button.add(Image(icon_name=icon_name, icon_size=14))
        button.connect("clicked", action)
        return button

    def _set_tab(self, tab_name: str) -> None:
        self.stack.set_visible_child_name(tab_name)
        if tab_name == "market":
            self.market_tab_button.add_style_class("active")
            self.wallets_tab_button.remove_style_class("active")
        else:
            self.wallets_tab_button.add_style_class("active")
            self.market_tab_button.remove_style_class("active")

    def _on_service_updated(self, *_args):
        self.render()

    def _on_destroy(self, *_args):
        safe_disconnect(self._service, getattr(self, "_service_handler", None))
        safe_disconnect(self, getattr(self, "_destroy_handler", None))

    def _on_search_changed(self, entry):
        self._query = entry.get_text()
        self.render()

    def _on_currency_selected(self, currency: str) -> None:
        self._service.set_currency(str(currency).lower())
        self.render()

    def _on_refresh_clicked(self, *_args):
        self._service.refresh()

    def _on_settings_clicked(self, *_args):
        from modules.settings_gui import open_settings

        open_settings()

    def _on_add_wallet_clicked(self, *_args):
        address = self.wallet_address.get_text()
        label = self.wallet_label.get_text()
        ok, reason = self._service.add_wallet(address, label)
        if ok:
            self.wallet_address.set_text("")
            self.wallet_label.set_text("")
            self._set_wallet_message(_("widget.markets.wallet_added"), success=True)
        elif reason == "duplicate_address":
            self._set_wallet_message(
                _("widget.markets.wallet_duplicate"), success=False
            )
        else:
            self._set_wallet_message(_("widget.markets.wallet_invalid"), success=False)
        self._refresh_wallet_rows(
            self._service.snapshot.wallets, self._service.snapshot
        )

    def _on_alert_toggle_clicked(self, *_args):
        enabled = self._service.toggle_notifications()
        self._set_wallet_message(
            _("widget.markets.alerts_on")
            if enabled
            else _("widget.markets.alerts_off"),
            success=True,
        )
        self.render()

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

    def _set_wallet_message(self, message: str, *, success: bool) -> None:
        self.wallet_message.set_label(message)
        if success:
            self.wallet_message.remove_style_class("error")
            self.wallet_message.add_style_class("success")
        else:
            self.wallet_message.remove_style_class("success")
            self.wallet_message.add_style_class("error")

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

    def _build_asset_row(
        self,
        asset: MarketAsset,
        currency: str,
        selected_symbol: str,
    ) -> Box:
        row = Box(
            name="markets-card",
            orientation="h",
            spacing=8,
            style_classes=["markets-card"],
            h_expand=True,
        )
        if asset.symbol == selected_symbol:
            row.add_style_class("selected")

        row.add(
            Image(
                icon_name=asset.glyph,
                icon_size=18,
                name="markets-card-icon",
                style_classes=["markets-card-icon"],
            )
        )

        labels = Box(orientation="v", spacing=1, h_expand=True)
        labels.add(
            Label(
                label=asset.symbol,
                style_classes=["markets-card-symbol"],
                h_align="start",
            )
        )
        labels.add(
            Label(
                label=asset.name,
                style_classes=["markets-card-name"],
                h_align="start",
            )
        )
        row.add(labels)

        graph = Graph(
            data=list(asset.graph_values or [0.5] * 4),
            min_value=0,
            max_value=1,
            line_width=1.6,
            fill=True,
            smooth=True,
            dynamic=False,
            size=(112, 28),
            style_classes=["graph", "markets-card-graph"],
            paint_readout=False,
        )
        row.add(graph)

        right = Box(orientation="v", spacing=1, h_align="end")
        right.add(
            Label(
                label=format_price(asset.price, currency),
                style_classes=["markets-card-price"],
                h_align="end",
            )
        )
        change = Label(
            label=format_change(asset.change_24h),
            style_classes=["markets-card-change"],
            h_align="end",
        )
        if asset.change_24h is not None:
            if asset.change_24h > 0:
                change.add_style_class("up")
            elif asset.change_24h < 0:
                change.add_style_class("down")
        right.add(change)
        row.add(right)
        return row

    def _refresh_wallet_rows(self, wallets: list[WatchedWallet], snapshot) -> None:
        rows = [self._build_wallet_row(wallet, snapshot) for wallet in wallets]
        if not rows:
            rows = [
                Label(
                    label=_("widget.markets.no_wallets"),
                    style_classes=["markets-empty"],
                    h_align="start",
                )
            ]
        self.wallet_rows.children = rows

    def _build_wallet_row(self, wallet: WatchedWallet, snapshot) -> Box:
        row = Box(
            name="markets-wallet-row",
            orientation="h",
            spacing=8,
            style_classes=["markets-wallet-row"],
            h_expand=True,
        )
        info = Box(orientation="v", spacing=1, h_expand=True)
        info.add(
            Label(
                label=wallet.label,
                style_classes=["markets-wallet-name"],
                h_align="start",
            )
        )
        info.add(
            Label(
                label=f"{wallet.chain} · {wallet.address[:6]}...{wallet.address[-5:]}",
                style_classes=["markets-wallet-address"],
                h_align="start",
            )
        )
        tx = "--" if wallet.tx_count is None else str(wallet.tx_count)
        balance = f"{wallet.balance:.6f}".rstrip("0").rstrip(".")
        value = _format_total(wallet.value, snapshot.currency)
        info.add(
            Label(
                label=_(
                    "widget.markets.wallet_meta",
                    balance=balance,
                    value=value,
                    tx=tx,
                ),
                style_classes=["markets-wallet-meta"],
                h_align="start",
            )
        )
        row.add(info)

        copy_button = Button(
            label=_("widget.markets.copy"), style_classes=["markets-mini"]
        )
        copy_button.connect("clicked", lambda *_: self._copy_wallet(wallet.address))
        row.add(copy_button)

        remove_button = Button(
            label=_("widget.markets.remove"), style_classes=["markets-mini", "danger"]
        )
        remove_button.connect("clicked", lambda *_: self._remove_wallet(wallet.id))
        row.add(remove_button)
        return row

    def _copy_wallet(self, address: str) -> None:
        copied = copy_to_clipboard(address, asynchronous=True)
        if copied:
            send_notification("BitDjinn", _("widget.markets.wallet_copied"))
            self._set_wallet_message(_("widget.markets.wallet_copied"), success=True)
        else:
            self._set_wallet_message(
                _("widget.markets.wallet_copy_failed"), success=False
            )

    def _remove_wallet(self, wallet_id: str) -> None:
        if self._service.remove_wallet(wallet_id):
            self._set_wallet_message(_("widget.markets.wallet_removed"), success=True)
        else:
            self._set_wallet_message(
                _("widget.markets.wallet_remove_failed"), success=False
            )
        self.render()

    def render(self, snapshot=None) -> None:
        snapshot = snapshot or self._service.snapshot
        selected_symbol = str(self._selected_symbol_provider() or "BTC").upper()

        filtered = self._filter_assets(snapshot.assets, self._query)
        self._refresh_market_rows(filtered, snapshot.currency, selected_symbol)
        self._refresh_wallet_rows(snapshot.wallets, snapshot)

        self.wallet_total.set_label(
            _("widget.markets.total_prefix")
            + " "
            + _format_total(snapshot.total_valuation, snapshot.currency)
        )
        self.footer.set_label(
            _("widget.markets.last_updated", time=snapshot.last_updated)
        )
        self.alert_button.set_label(
            _("widget.markets.alerts_on")
            if snapshot.notify_enabled
            else _("widget.markets.alerts_off")
        )
        for currency, button in self.currency_buttons.items():
            if currency == snapshot.currency:
                button.add_style_class("active")
            else:
                button.remove_style_class("active")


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
            lambda: str(self.config.get("widget_coin", "BTC")).upper()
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
        self._service = get_markets_service()
        self._menu: MarketsMenu | None = None
        self._assets: list[MarketAsset] = []
        self._currency = str(self.config.get("currency", "usd")).lower()
        self._selected_symbol = str(
            self.config.get(
                "widget_coin",
                _MARKETS_DEFAULTS.get("widget_coin", "BTC"),
            )
        ).upper()
        self._ticker_icon_size = 14

        self._icon = Image(
            icon_name="image-missing",
            icon_size=self._ticker_icon_size,
            style_classes=["markets-pill-icon"],
        )
        self._symbol_label = Label(
            label="BTC", style_classes=["panel-text", "markets-pill-coin"]
        )
        self._price_label = Label(
            label="--", style_classes=["panel-text", "markets-pill-price"]
        )
        self._change_label = Label(
            label="--",
            style_classes=["panel-text", "markets-pill-change"],
        )
        self.container_box.add(self._icon)
        self.container_box.add(self._symbol_label)
        self.container_box.add(self._price_label)
        self.container_box.add(self._change_label)

        self.set_tooltip_if_enabled(
            _("widget.markets.tooltip"),
            default=self.config.get("tooltip", _MARKETS_DEFAULTS.get("tooltip", True)),
        )

        self.setup_popover(self._make_popover, connect_clicked=False)
        self._press_handler = self.connect("button-press-event", self._on_button_press)
        self._scroll_handler = self.connect("scroll-event", self._on_scroll)
        self._service_handler = self._service.connect(
            "updated", self._on_service_updated
        )
        self._destroy_handler = self.connect("destroy", self._on_destroy)

        self._service.configure(self.config)
        self._sync_snapshot(self._service.snapshot)

    def _make_popover(self) -> MarketsMenu:
        self._menu = MarketsMenu(
            parent=self,
            service=self._service,
            config=self.config,
            selected_symbol_provider=lambda: self._selected_symbol,
        )
        return self._menu

    def _asset_by_symbol(self, symbol: str) -> MarketAsset | None:
        for asset in self._assets:
            if asset.symbol == symbol:
                return asset
        return None

    def _selected_asset(self) -> MarketAsset | None:
        asset = self._asset_by_symbol(self._selected_symbol)
        if asset is not None:
            return asset
        return self._assets[0] if self._assets else None

    def _sync_snapshot(self, snapshot) -> None:
        self._assets = list(snapshot.assets)
        self._currency = snapshot.currency
        if self._selected_symbol not in {asset.symbol for asset in self._assets}:
            self._selected_symbol = snapshot.widget_coin
            if self._selected_symbol not in {asset.symbol for asset in self._assets}:
                self._selected_symbol = (
                    self._assets[0].symbol if self._assets else "BTC"
                )
        self._update_ticker()
        if self._menu:
            self._menu.render(snapshot)

    def _update_ticker(self) -> None:
        asset = self._selected_asset()
        if asset is None:
            self._icon.set_from_icon_name("image-missing", self._ticker_icon_size)
            self._symbol_label.set_label("--")
            self._price_label.set_label("--")
            self._change_label.set_label("--")
            return

        self._icon.set_from_icon_name(asset.glyph, self._ticker_icon_size)
        self._symbol_label.set_label(asset.symbol)
        self._price_label.set_label(format_price(asset.price, self._currency))
        self._change_label.set_label(format_change(asset.change_24h))
        self._change_label.remove_style_class("up")
        self._change_label.remove_style_class("down")
        if asset.change_24h is not None:
            if asset.change_24h > 0:
                self._change_label.add_style_class("up")
            elif asset.change_24h < 0:
                self._change_label.add_style_class("down")

        if self.tooltips_enabled and self.config.get("tooltip", True):
            self.set_tooltip_text(
                _("widget.markets.ticker_tooltip", coin=asset.name, symbol=asset.symbol)
            )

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
        if not self._assets:
            return False
        symbols = [asset.symbol for asset in self._assets]
        try:
            index = symbols.index(self._selected_symbol)
        except ValueError:
            index = 0
        self._selected_symbol = symbols[(index + step) % len(symbols)]
        self._update_ticker()
        return True

    def _on_destroy(self, *_args):
        safe_disconnect(self._service, getattr(self, "_service_handler", None))
        safe_disconnect(self, getattr(self, "_press_handler", None))
        safe_disconnect(self, getattr(self, "_scroll_handler", None))
        safe_disconnect(self, getattr(self, "_destroy_handler", None))
        self._menu = None
