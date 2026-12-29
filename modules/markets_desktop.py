from __future__ import annotations

from fabric.widgets.box import Box
from fabric.widgets.image import Image
from fabric.widgets.label import Label

from services import get_markets_service
from services.markets import MarketAsset, MarketsSnapshot, format_change, format_price
from shared.graph import Graph
from shared.widget_container import BaseWindow
from utils.functions import get_defaults, safe_disconnect
from utils.i18n import _
from widgets.markets import DashboardButton

_MARKETS_DEFAULTS = get_defaults("modules.markets", {})


def _format_total(total: float | None, currency: str) -> str:
    if total is None:
        return "--"
    if total == 0:
        symbol = {"cny": "¥", "eur": "€"}.get(currency.lower(), "$")
        return f"{symbol}0.00"
    return format_price(total, currency)


class MarketsDesktop(BaseWindow):
    """Optional desktop HUD for the configured market asset."""

    def __init__(self, config, **kwargs):
        self._module_config = config.get("modules", {}).get("markets", {})
        self._widget_config = config.get("widgets", {}).get("markets", {})
        self._coin = str(self._widget_config.get("widget_coin", "BTC")).upper()
        self._service = get_markets_service()

        self._icon = Image(icon_name="image-missing", icon_size=18)
        self._symbol = Label(style_classes=["markets-desktop-symbol"], h_align="start")
        self._price = Label(style_classes=["markets-desktop-price"], h_align="start")
        self._change = Label(style_classes=["markets-desktop-change"], h_align="start")
        self._graph = Graph(
            data=[0.5] * 4,
            min_value=0,
            max_value=1,
            line_width=1.6,
            fill=True,
            smooth=True,
            dynamic=False,
            size=(216, 42),
            style_classes=["graph", "markets-desktop-graph"],
            paint_readout=False,
        )
        self._total = Label(style_classes=["markets-desktop-total"], h_align="start")
        self._dashboard = DashboardButton(
            service=self._service,
            config=self._widget_config,
            selected_symbol_provider=lambda: self._coin,
        )

        header = Box(
            name="markets-desktop-header",
            orientation="h",
            spacing=8,
            children=[self._icon, self._symbol, self._price, self._change],
        )
        content = Box(
            name="markets-desktop",
            orientation="v",
            spacing=8,
            h_expand=True,
            children=[
                header,
                self._graph,
                self._total,
                self._dashboard,
            ],
        )

        super().__init__(
            name="markets_desktop",
            layer=self._module_config.get("layer", _MARKETS_DEFAULTS["layer"]),
            anchor=self._module_config.get("anchor", _MARKETS_DEFAULTS["anchor"]),
            child=content,
            **kwargs,
        )
        self.set_size_request(240, -1)
        self._service_handler = self._service.connect("updated", self._on_updated)
        self._service.configure(self._widget_config)
        self._render(self._service.snapshot)
        self.connect("destroy", self._on_destroy)

    @staticmethod
    def select_asset(snapshot: MarketsSnapshot, symbol: str) -> MarketAsset | None:
        """Choose configured asset, falling back to the first live asset."""
        wanted = str(symbol or "").upper()
        return next(
            (asset for asset in snapshot.assets if asset.symbol == wanted),
            snapshot.assets[0] if snapshot.assets else None,
        )

    @staticmethod
    def render_values(snapshot: MarketsSnapshot, symbol: str) -> dict:
        """Return display values for the HUD without requiring GTK."""
        asset = MarketsDesktop.select_asset(snapshot, symbol)
        if asset is None:
            return {
                "symbol": "--",
                "name": "--",
                "price": "--",
                "change": "--",
                "graph": [0.5] * 4,
                "total": "--",
            }
        return {
            "symbol": asset.symbol,
            "name": asset.name,
            "price": format_price(asset.price, snapshot.currency),
            "change": format_change(asset.change_24h),
            "graph": list(asset.graph_values or [0.5] * 4),
            "total": _format_total(snapshot.total_valuation, snapshot.currency),
        }

    @staticmethod
    def dashboard_button_class():
        return DashboardButton

    def _on_updated(self, *_args):
        self._render(self._service.snapshot)

    def _render(self, snapshot: MarketsSnapshot):
        asset = self.select_asset(snapshot, self._coin)
        values = self.render_values(snapshot, self._coin)
        self._symbol.set_label(values["symbol"])
        self._price.set_label(values["price"])
        self._change.set_label(values["change"])
        self._total.set_label(
            _("widget.markets.total_prefix") + " " + values["total"]
        )
        self._graph.data = values["graph"]
        self._icon.set_from_icon_name(asset.glyph if asset else "image-missing", 18)
        self._change.remove_style_class("up")
        self._change.remove_style_class("down")
        if asset and asset.change_24h is not None:
            if asset.change_24h > 0:
                self._change.add_style_class("up")
            elif asset.change_24h < 0:
                self._change.add_style_class("down")

    def _on_destroy(self, *_args):
        safe_disconnect(self._service, getattr(self, "_service_handler", None))
        self._dashboard.destroy()
