"""Market prices and Wise currency rates for the markets widget.

Behavior adapted from BitDjinn, copyright (c) 2026 nirvam, MIT licensed:

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from threading import Thread

import httpx
from fabric import Service
from fabric.core.service import Signal
from fabric.utils import GLib, idle_add, logger

from utils.constants import APPLICATION_NAME, USER_STATE_DIR
from utils.functions import get_http_client, write_json_file

COINS = (
    ("bitcoin", "BTC", "Bitcoin", "currency-bitcoin"),
    ("ethereum", "ETH", "Ethereum", "currency-ethereum"),
    ("solana", "SOL", "Solana", "currency-solana"),
    ("binancecoin", "BNB", "BNB", "brand-binance"),
    ("ripple", "XRP", "XRP", "currency-ripple"),
    ("dogecoin", "DOGE", "Dogecoin", "currency-dogecoin"),
    ("tether", "USDT", "Tether", "currency-dollar"),
    ("usd-coin", "USDC", "USD Coin", "currency-dollar"),
)
CURRENCY_RATES = (
    ("AED", "UAE Dirham", "Dh"),
    ("AUD", "Australian Dollar", "A$"),
    ("BDT", "Bangladeshi Taka", "৳"),
    ("BRL", "Brazilian Real", "R$"),
    ("CAD", "Canadian Dollar", "C$"),
    ("CHF", "Swiss Franc", "Fr"),
    ("CNY", "Chinese Yuan", "¥"),
    ("CZK", "Czech Koruna", "Kč"),
    ("DKK", "Danish Krone", "kr"),
    ("EGP", "Egyptian Pound", "E£"),
    ("EUR", "Euro", "€"),
    ("GBP", "British Pound", "£"),
    ("HKD", "Hong Kong Dollar", "HK$"),
    ("HUF", "Hungarian Forint", "Ft"),
    ("IDR", "Indonesian Rupiah", "Rp"),
    ("ILS", "Israeli New Shekel", "₪"),
    ("INR", "Indian Rupee", "₹"),
    ("JPY", "Japanese Yen", "¥"),
    ("KES", "Kenyan Shilling", "KSh"),
    ("KRW", "South Korean Won", "₩"),
    ("LKR", "Sri Lankan Rupee", "Rs"),
    ("MXN", "Mexican Peso", "MX$"),
    ("MYR", "Malaysian Ringgit", "RM"),
    ("NGN", "Nigerian Naira", "₦"),
    ("NOK", "Norwegian Krone", "kr"),
    ("NPR", "Nepalese Rupee", "Rs"),
    ("NZD", "New Zealand Dollar", "NZ$"),
    ("PHP", "Philippine Peso", "₱"),
    ("PKR", "Pakistani Rupee", "Rs"),
    ("PLN", "Polish Zloty", "zł"),
    ("SAR", "Saudi Riyal", "SR"),
    ("SEK", "Swedish Krona", "kr"),
    ("SGD", "Singapore Dollar", "S$"),
    ("THB", "Thai Baht", "฿"),
    ("TRY", "Turkish Lira", "₺"),
    ("VND", "Vietnamese Dong", "₫"),
    ("ZAR", "South African Rand", "R"),
)
USD_CURRENCY = ("USD", "US Dollar", "$")
EXCHANGE_CURRENCIES = ("USD", *tuple(row[0] for row in CURRENCY_RATES))
COIN_CURRENCIES = (
    *tuple(code.lower() for code in EXCHANGE_CURRENCIES),
    "usdt",
    "usdc",
)
CURRENCY_SYMBOLS = {
    "USD": "$",
    "USDT": "$",
    "USDC": "$",
    **{code: symbol for code, _name, symbol in CURRENCY_RATES},
}
MARKETS_URL = "https://api.coingecko.com/api/v3/coins/markets"
RATES_URL = "https://api.coingecko.com/api/v3/simple/price"
WISE_HISTORY_URL = "https://wise.com/rates/history+live"


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (ValueError, OverflowError):
        return None


def format_price(price, currency="usd"):
    price = _number(price)
    if price is None or price == 0:
        return "--"
    symbol = CURRENCY_SYMBOLS.get(str(currency).upper(), "$")
    if price >= 1000:
        whole = math.floor(price)
        cents = math.floor((price - whole) * 100 + 0.5)
        if cents >= 100:
            whole += 1
            cents = 0
        return f"{symbol}{whole:,}.{cents:02d}"
    digits = 2 if price >= 1 else 4 if price >= 0.0001 else 6
    return f"{symbol}{price:,.{digits}f}"


def format_rate(rate):
    rate = _number(rate)
    if rate is None or rate <= 0:
        return "--"
    if rate >= 1000:
        return f"{rate:,.2f}"
    if rate >= 100:
        return f"{rate:,.3f}"
    if rate >= 1:
        return f"{rate:,.4f}"
    return f"{rate:.6f}"


def format_change(change):
    change = _number(change)
    if change is None:
        return "--"
    return f"{change:+.2f}%" if change > 0 else f"{change:.2f}%"


def normalize_graph(history):
    values = [
        number for value in (history or []) if (number := _number(value)) is not None
    ][-36:]
    if len(values) < 2:
        return [0.5] * 4
    low, high = min(values), max(values)
    if high - low <= 0.0000001:
        return [0.5] * len(values)
    return [0.08 + (value - low) / (high - low) * 0.84 for value in values]


@dataclass
class MarketAsset:
    """One fixed market asset, with optional live data."""

    id: str
    symbol: str
    name: str
    glyph: str
    base_usd_price: float | None = None
    price: float | None = None
    change_24h: float | None = None
    volume_24h: float | None = None
    high_24h: float | None = None
    low_24h: float | None = None
    history: list[float] = field(default_factory=list)
    graph_values: list[float] = field(default_factory=lambda: [0.5] * 4)


@dataclass
class CurrencyRate:
    """One Wise exchange rate against USD, with optional history."""

    code: str
    name: str
    symbol: str
    rate: float | None = None
    change_24h: float | None = None
    history: list[float] = field(default_factory=list)
    graph_values: list[float] = field(default_factory=lambda: [0.5] * 4)


@dataclass
class MarketsSnapshot:
    """A detached view of current market and currency state."""

    assets: list[MarketAsset]
    currencies: list[CurrencyRate]
    coin_currency: str
    exchange_currency: str
    rates: dict[str, float]
    is_updating: bool
    last_updated: str


def _currency_snapshot(code, name, symbol, rate, history):
    history = list(history)
    change = None
    if len(history) >= 2 and history[0] > 0:
        change = _number((history[-1] - history[0]) / history[0] * 100)
    return CurrencyRate(
        code,
        name,
        symbol,
        rate=_number(rate),
        change_24h=change,
        history=history,
        graph_values=normalize_graph(history),
    )


class MarketsService(Service):
    """Poll market and currency data without blocking the GTK main loop."""

    @Signal
    def updated(self) -> None:
        """Emitted on the GTK main loop after a snapshot changes."""

    def __init__(self, *, client=None, state_path=None):
        super().__init__()
        self._client = client
        self._state_path = Path(
            state_path or Path(USER_STATE_DIR) / APPLICATION_NAME / "markets_state.json"
        )
        self._assets = [MarketAsset(*coin) for coin in COINS]
        self._currencies = [CurrencyRate(*row) for row in CURRENCY_RATES]
        self._rates = {code: 1.0 for code in COIN_CURRENCIES}
        self._rates.update({"cny": 7.25, "eur": 0.92})
        self._coin_currency = "usd"
        self._exchange_currency = "USD"
        self._interval = 60
        self._market_due = self._rates_due = 0.0
        self._failures = 0
        self._last_updated = "--"
        self._source = 0
        self._running = False
        self._in_flight = False
        self._generation = 0
        self._saved_coin_currency = False
        self._saved_exchange_currency = False
        self._load()

    @property
    def snapshot(self):
        rate = self._rates[self._coin_currency]
        assets = [
            replace(
                a,
                price=_number(a.base_usd_price * rate)
                if a.base_usd_price is not None
                else None,
                volume_24h=_number(a.volume_24h * rate)
                if a.volume_24h is not None
                else None,
                high_24h=_number(a.high_24h * rate) if a.high_24h is not None else None,
                low_24h=_number(a.low_24h * rate) if a.low_24h is not None else None,
                history=list(a.history),
                graph_values=normalize_graph(a.history),
            )
            for a in self._assets
        ]
        return MarketsSnapshot(
            assets,
            self._snapshot_currencies(),
            self._coin_currency,
            self._exchange_currency,
            dict(self._rates),
            self._in_flight,
            self._last_updated,
        )

    def _snapshot_currencies(self):
        base = self._exchange_currency
        if base == "USD":
            return [
                _currency_snapshot(c.code, c.name, c.symbol, c.rate, c.history)
                for c in self._currencies
            ]
        base_item = next((c for c in self._currencies if c.code == base), None)
        if base_item is None or base_item.rate is None or base_item.rate <= 0:
            rows = [
                USD_CURRENCY,
                *[
                    (c.code, c.name, c.symbol)
                    for c in self._currencies
                    if c.code != base
                ],
            ]
            rows.sort(key=lambda row: row[0])
            return [CurrencyRate(code, name, symbol) for code, name, symbol in rows]
        base_rate = base_item.rate
        base_history = [value for value in base_item.history if value > 0]
        raw = [
            (
                USD_CURRENCY,
                1.0 / base_rate,
                [1.0 / value for value in base_history],
            )
        ]
        for item in self._currencies:
            if item.code == base:
                continue
            if item.rate is None or item.rate <= 0:
                raw.append(((item.code, item.name, item.symbol), None, []))
                continue
            count = min(len(item.history), len(base_history))
            history = (
                [
                    target / base_value
                    for target, base_value in zip(
                        item.history[-count:], base_history[-count:]
                    )
                    if base_value > 0
                ]
                if count
                else []
            )
            raw.append(
                (
                    (item.code, item.name, item.symbol),
                    item.rate / base_rate,
                    history,
                )
            )
        raw.sort(key=lambda row: row[0][0])
        return [_currency_snapshot(*meta, rate, history) for meta, rate, history in raw]

    def configure(self, config: dict) -> None:
        config = config or {}
        coin_currency = str(config.get("coin_currency", "usd")).lower()
        if not self._saved_coin_currency and coin_currency in COIN_CURRENCIES:
            self._coin_currency = coin_currency
        exchange_currency = str(config.get("exchange_currency", "usd")).upper()
        if (
            not self._saved_exchange_currency
            and exchange_currency in EXCHANGE_CURRENCIES
        ):
            self._exchange_currency = exchange_currency
        self._interval = self._bounded(config.get("interval"), 30, 600)
        if not self._running:
            self._running = True
            self._source = GLib.timeout_add_seconds(1, self._tick)
            self.refresh()
        self.emit("updated")

    @staticmethod
    def _bounded(value, minimum, maximum):
        number = _number(value)
        return min(maximum, max(minimum, int(number))) if number is not None else 60

    def _tick(self):
        if not self._running:
            return False
        now = time.monotonic()
        self._start(now >= self._market_due)
        return True

    def refresh(self) -> None:
        if self._running:
            self._start(True)

    def _start(self, market):
        if self._in_flight or not market:
            return
        self._in_flight = True
        rates = time.monotonic() >= self._rates_due
        generation = self._generation
        self.emit("updated")

        def worker():
            client = self._client or get_http_client()
            fx = self._fetch_rates(client) if rates else None
            data = self._fetch_market(client)
            currency_data = self._fetch_currencies(client)
            idle_add(self._finish, generation, market, rates, fx, data, currency_data)

        Thread(target=worker, daemon=True).start()

    @staticmethod
    def _request(client, method, url, **kwargs):
        try:
            response = getattr(client, method)(url, timeout=10.0, **kwargs)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError, TypeError, OSError):
            return None

    def _fetch_rates(self, client):
        return self._request(
            client,
            "get",
            RATES_URL,
            params={"ids": "bitcoin", "vs_currencies": "usd,cny,eur"},
        )

    def _fetch_market(self, client):
        return self._request(
            client,
            "get",
            MARKETS_URL,
            params={
                "vs_currency": "usd",
                "ids": ",".join(c[0] for c in COINS),
                "sparkline": "true",
                "price_change_percentage": "24h",
            },
        )

    def _fetch_currency(self, client, code):
        data = self._request(
            client,
            "get",
            WISE_HISTORY_URL,
            params={
                "source": "USD",
                "target": code,
                "length": 1,
                "resolution": "hourly",
                "unit": "day",
            },
        )
        if not isinstance(data, list):
            return None
        values = []
        for item in data:
            if not isinstance(item, dict):
                continue
            value = _number(item.get("value"))
            if value is not None and value > 0:
                values.append(value)
        return values[-36:] if values else None

    def _fetch_currencies(self, client):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(
                pool.map(
                    lambda row: (row[0], self._fetch_currency(client, row[0])),
                    CURRENCY_RATES,
                )
            )
        return {code: values for code, values in results if values}

    def _finish(self, generation, market, rates_requested, fx, data, currency_data):
        if not self._running or generation != self._generation:
            return False
        self._in_flight = False
        now = time.monotonic()
        updated = False
        if market:
            entries = (
                {
                    item["id"]: item
                    for item in data
                    if isinstance(item, dict) and isinstance(item.get("id"), str)
                }
                if isinstance(data, list)
                else {}
            )
            for asset in self._assets:
                item = entries.get(asset.id)
                if not item:
                    continue
                price = _number(item.get("current_price"))
                if price is not None and price > 0:
                    asset.base_usd_price = price
                    updated = True
                for attr, key in (
                    ("change_24h", "price_change_percentage_24h"),
                    ("volume_24h", "total_volume"),
                    ("high_24h", "high_24h"),
                    ("low_24h", "low_24h"),
                ):
                    value = _number(item.get(key))
                    if value is not None and (attr == "change_24h" or value >= 0):
                        setattr(asset, attr, value)
                spark = item.get("sparkline_in_7d")
                points = spark.get("price") if isinstance(spark, dict) else None
                valid = [_number(v) for v in points] if isinstance(points, list) else []
                if valid and all(v is not None and v >= 0 for v in valid):
                    asset.history = valid[-36:]
                elif price is not None and price > 0:
                    asset.history = [*asset.history, price][-36:]
        currency_updated = False
        wise_codes = set()
        if isinstance(currency_data, dict):
            for item in self._currencies:
                values = currency_data.get(item.code)
                if not values:
                    continue
                item.rate = values[-1]
                item.history = list(values[-36:])
                if len(values) >= 2 and values[0] > 0:
                    item.change_24h = (item.rate - values[0]) / values[0] * 100
                self._rates[item.code.lower()] = item.rate
                wise_codes.add(item.code.lower())
                currency_updated = True
        if rates_requested:
            bitcoin = fx.get("bitcoin") if isinstance(fx, dict) else None
            usd = _number(bitcoin.get("usd")) if isinstance(bitcoin, dict) else None
            if usd and usd > 0:
                for currency in ("cny", "eur"):
                    if currency in wise_codes:
                        continue
                    value = _number(bitcoin.get(currency))
                    if value and value > 0:
                        ratio = _number(value / usd)
                        if ratio and ratio > 0:
                            self._rates[currency] = ratio
                self._rates_due = now + 1800
        if updated or currency_updated:
            self._last_updated = time.strftime("%H:%M:%S")
        if updated:
            self._failures = 0
            self._market_due = now + self._interval
        else:
            self._failures += 1
            self._market_due = now + min(
                600, self._interval * 2 ** min(self._failures, 4)
            )
        self._save()
        self.emit("updated")
        return False

    def set_coin_currency(self, coin_currency: str) -> None:
        coin_currency = coin_currency.lower() if isinstance(coin_currency, str) else ""
        if coin_currency not in COIN_CURRENCIES:
            return
        self._coin_currency = coin_currency
        self._saved_coin_currency = True
        self._save()
        self.emit("updated")

    def set_exchange_currency(self, exchange_currency: str) -> None:
        exchange_currency = (
            exchange_currency.upper() if isinstance(exchange_currency, str) else ""
        )
        if exchange_currency not in EXCHANGE_CURRENCIES:
            return
        self._exchange_currency = exchange_currency
        self._saved_exchange_currency = True
        self._save()
        self.emit("updated")

    def stop(self) -> None:
        self._running = False
        self._generation += 1
        self._in_flight = False
        if self._source:
            GLib.source_remove(self._source)
            self._source = 0

    def _save(self):
        payload = {
            "coin_currency": self._coin_currency,
            "exchange_currency": self._exchange_currency,
            "rates": self._rates,
            "price_history": {a.id: a.history for a in self._assets},
            "exchange_history": {c.code: c.history for c in self._currencies},
        }
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            write_json_file(str(self._state_path), payload, sync=True)
        except OSError as exc:
            logger.warning(f"[Markets] Cannot save state: {exc}")

    def _load(self):
        try:
            data = json.loads(self._state_path.read_text())
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        if data.get("coin_currency") in COIN_CURRENCIES:
            self._coin_currency = data["coin_currency"]
            self._saved_coin_currency = True
        if data.get("exchange_currency") in EXCHANGE_CURRENCIES:
            self._exchange_currency = data["exchange_currency"]
            self._saved_exchange_currency = True
        rates = data.get("rates")
        if isinstance(rates, dict):
            for currency in COIN_CURRENCIES:
                value = _number(rates.get(currency))
                if value is not None and value > 0:
                    self._rates[currency] = value
        history = data.get("price_history")
        if isinstance(history, dict):
            for asset in self._assets:
                values = history.get(asset.id)
                if isinstance(values, list):
                    asset.history = [
                        n for v in values if (n := _number(v)) is not None and n >= 0
                    ][-36:]
        exchange_history = data.get("exchange_history")
        if isinstance(exchange_history, dict):
            for currency in self._currencies:
                values = exchange_history.get(currency.code)
                if isinstance(values, list):
                    valid = [
                        n for v in values if (n := _number(v)) is not None and n > 0
                    ][-36:]
                    if valid:
                        currency.history = valid
                        currency.rate = valid[-1]
