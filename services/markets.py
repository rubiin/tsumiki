"""Market prices and read-only wallet tracking for the markets widget.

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
import re
import time
import uuid
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from threading import Thread

import httpx
from fabric import Service
from fabric.core.service import Signal
from fabric.utils import GLib, idle_add, logger

from utils.constants import APPLICATION_NAME, USER_STATE_DIR
from utils.functions import get_http_client, send_notification, write_json_file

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
CURRENCIES = ("usd", "cny", "eur", "usdt", "usdc")
MARKETS_URL = "https://api.coingecko.com/api/v3/coins/markets"
RATES_URL = "https://api.coingecko.com/api/v3/simple/price"
ETH_URL = "https://ethereum-rpc.publicnode.com"
SOL_URL = "https://api.mainnet-beta.solana.com"
BASE58 = r"[1-9A-HJ-NP-Za-km-z]"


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
    symbol = {"cny": "¥", "eur": "€"}.get(str(currency).lower(), "$")
    if price >= 1000:
        whole = math.floor(price)
        cents = math.floor((price - whole) * 100 + 0.5)
        if cents >= 100:
            whole += 1
            cents = 0
        return f"{symbol}{whole:,}.{cents:02d}"
    digits = 2 if price >= 1 else 4 if price >= 0.0001 else 6
    return f"{symbol}{price:,.{digits}f}"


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


def detect_chain(address):
    if not isinstance(address, str):
        return "unknown"
    address = address.strip()
    if re.fullmatch(r"0[xX][0-9a-fA-F]{40}", address):
        return "ETH"
    if re.fullmatch(r"(?i:bc1)[a-zA-Z0-9]{39,59}", address):
        return "BTC"
    if re.fullmatch(rf"[13]{BASE58}{{25,34}}", address):
        return "BTC"
    if re.fullmatch(rf"{BASE58}{{32,44}}", address):
        return "SOL"
    return "unknown"


def is_valid_address(address):
    return detect_chain(address) != "unknown"


def short_address(address):
    if not isinstance(address, str):
        return ""
    return address if len(address) <= 12 else f"{address[:6]}...{address[-5:]}"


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
class WatchedWallet:
    """A read-only wallet and its latest successful poll."""

    id: str
    address: str
    chain: str
    label: str
    balance: float = 0.0
    value: float | None = None
    tx_count: int | None = None
    initialized: bool = False
    last_checked: str = "--"


@dataclass
class MarketsSnapshot:
    """A detached view of current market and wallet state."""

    assets: list[MarketAsset]
    wallets: list[WatchedWallet]
    currency: str
    rates: dict[str, float]
    notify_enabled: bool
    widget_coin: str
    total_valuation: float | None
    is_updating: bool
    last_updated: str


class MarketsService(Service):
    """Poll market and wallet data without blocking the GTK main loop."""

    @Signal
    def updated(self) -> None:
        """Emitted on the GTK main loop after a snapshot changes."""

    def __init__(self, *, client=None, state_path=None, notify=None):
        super().__init__()
        self._client = client
        self._state_path = Path(
            state_path or Path(USER_STATE_DIR) / APPLICATION_NAME / "markets_state.json"
        )
        self._notify = notify or send_notification
        self._assets = [MarketAsset(*coin) for coin in COINS]
        self._wallets = []
        self._rates = {"usd": 1.0, "usdt": 1.0, "usdc": 1.0, "cny": 7.25, "eur": 0.92}
        self._currency = "usd"
        self._notify_enabled = True
        self._widget_coin = "BTC"
        self._interval = self._wallet_interval = 60
        self._market_due = self._wallet_due = self._rates_due = 0.0
        self._failures = 0
        self._last_updated = "--"
        self._source = 0
        self._running = False
        self._in_flight = False
        self._generation = 0
        self._saved_currency = self._saved_notify = False
        self._load()

    @property
    def snapshot(self):
        rate = self._rates[self._currency]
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
        prices = {a.symbol: a.price for a in assets}
        wallets = [
            replace(
                w,
                value=_number(w.balance * prices[w.chain])
                if prices.get(w.chain) is not None
                else None,
            )
            for w in self._wallets
        ]
        values = [w.value for w in wallets if w.value is not None]
        total = _number(sum(values)) if values or not wallets else None
        return MarketsSnapshot(
            assets,
            wallets,
            self._currency,
            dict(self._rates),
            self._notify_enabled,
            self._widget_coin,
            total,
            self._in_flight,
            self._last_updated,
        )

    def configure(self, config: dict) -> None:
        config = config or {}
        currency = str(config.get("currency", "usd")).lower()
        if not self._saved_currency and currency in CURRENCIES:
            self._currency = currency
        if not self._saved_notify and isinstance(config.get("notify_tx", True), bool):
            self._notify_enabled = config.get("notify_tx", True)
        coin = str(config.get("widget_coin", "BTC")).upper()
        self._widget_coin = coin if coin in {c[1] for c in COINS} else "BTC"
        self._interval = self._bounded(config.get("interval"), 30, 600)
        self._wallet_interval = self._bounded(config.get("wallet_interval"), 15, 1800)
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
        self._start(now >= self._market_due, now >= self._wallet_due)
        return True

    def refresh(self) -> None:
        if self._running:
            self._start(True, True)

    def _start(self, market, wallets):
        if self._in_flight or not (market or wallets):
            return
        self._in_flight = True
        targets = [(w.id, w.address, w.chain) for w in self._wallets] if wallets else []
        rates = market and time.monotonic() >= self._rates_due
        generation = self._generation
        self.emit("updated")

        def worker():
            client = self._client or get_http_client()
            fx = self._fetch_rates(client) if rates else None
            data = self._fetch_market(client) if market else None
            results = [
                (wid, self._fetch_wallet(client, address, chain))
                for wid, address, chain in targets
            ]
            idle_add(
                self._finish, generation, market, wallets, rates, fx, data, results
            )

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

    def _fetch_wallet(self, client, address, chain):
        if detect_chain(address) != chain:
            return None
        if chain == "BTC":
            data = self._request(
                client, "get", f"https://mempool.space/api/address/{address}"
            )
            if not isinstance(data, dict):
                return None
            a, b = data.get("chain_stats"), data.get("mempool_stats")
            if not isinstance(a, dict) or not isinstance(b, dict):
                return None
            nums = [
                _number(x.get(k))
                for x in (a, b)
                for k in ("funded_txo_sum", "spent_txo_sum", "tx_count")
            ]
            if any(n is None or n < 0 for n in nums):
                return None
            return max(0, nums[0] - nums[1] + nums[3] - nums[4]) / 1e8, int(
                nums[2] + nums[5]
            )
        url = ETH_URL if chain == "ETH" else SOL_URL

        def rpc(method, params, ident):
            return self._request(
                client,
                "post",
                url,
                json={
                    "jsonrpc": "2.0",
                    "id": ident,
                    "method": method,
                    "params": params,
                },
            )

        if chain == "ETH":
            balance = rpc("eth_getBalance", [address, "latest"], 1)
            count = rpc("eth_getTransactionCount", [address, "latest"], 2)
            try:
                value = int(balance["result"], 16)
            except (TypeError, KeyError, ValueError, OverflowError):
                return None
            try:
                tx = int(count["result"], 16)
                if tx < 0:
                    tx = None
            except (TypeError, KeyError, ValueError, OverflowError):
                tx = None
            return (value / 1e18, tx) if value >= 0 else None
        if chain == "SOL":
            result = rpc("getBalance", [address], 1)
            try:
                value = _number(result["result"]["value"])
                return (value / 1e9, None) if value is not None and value >= 0 else None
            except (TypeError, KeyError):
                return None
        return None

    def _finish(self, generation, market, wallets, rates_requested, fx, data, results):
        if not self._running or generation != self._generation:
            return False
        self._in_flight = False
        now = time.monotonic()
        if rates_requested:
            bitcoin = fx.get("bitcoin") if isinstance(fx, dict) else None
            usd = _number(bitcoin.get("usd")) if isinstance(bitcoin, dict) else None
            if usd and usd > 0:
                for currency in ("cny", "eur"):
                    value = _number(bitcoin.get(currency))
                    if value and value > 0:
                        ratio = _number(value / usd)
                        if ratio and ratio > 0:
                            self._rates[currency] = ratio
                self._rates_due = now + 1800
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
            updated = False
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
            if updated:
                self._failures = 0
                self._market_due = now + self._interval
                self._last_updated = time.strftime("%H:%M:%S")
            else:
                self._failures += 1
                self._market_due = now + min(
                    600, self._interval * 2 ** min(self._failures, 4)
                )
        if wallets:
            self._wallet_due = now + self._wallet_interval
            by_id = {wallet.id: wallet for wallet in self._wallets}
            for wallet_id, result in results:
                wallet = by_id.get(wallet_id)
                if wallet is None or result is None:
                    continue
                balance, tx = result
                delta = balance - wallet.balance
                significant = abs(
                    Decimal(str(balance)) - Decimal(str(wallet.balance))
                ) > Decimal("0.000001")
                new_tx = (
                    tx is not None
                    and wallet.tx_count is not None
                    and tx > wallet.tx_count
                )
                if (
                    wallet.initialized
                    and self._notify_enabled
                    and (significant or new_tx)
                ):
                    if significant:
                        direction = "increased" if delta > 0 else "decreased"
                        body = (
                            f"{wallet.label}: {wallet.chain} balance {direction} "
                            f"by {abs(delta):.4f}"
                        )
                    else:
                        body = (
                            f"{wallet.label}: new {wallet.chain} transaction detected"
                        )
                    try:
                        self._notify("BitDjinn", body)
                    except Exception as exc:
                        logger.warning(f"[Markets] Notification failed: {exc}")
                wallet.balance = balance
                if tx is not None:
                    wallet.tx_count = tx
                wallet.initialized = True
                wallet.last_checked = time.strftime("%H:%M:%S")
        self._save()
        self.emit("updated")
        return False

    def set_currency(self, currency: str) -> None:
        currency = currency.lower() if isinstance(currency, str) else ""
        if currency not in CURRENCIES:
            return
        self._currency = currency
        self._saved_currency = True
        self._save()
        self.emit("updated")

    def add_wallet(self, address: str, label: str = "") -> tuple[bool, str | None]:
        address = address.strip() if isinstance(address, str) else ""
        chain = detect_chain(address)
        if chain == "unknown":
            return False, "invalid_address"
        if any(w.address.lower() == address.lower() for w in self._wallets):
            return False, "duplicate_address"
        label = label.strip() if isinstance(label, str) else ""
        self._wallets.append(
            WatchedWallet(
                uuid.uuid4().hex,
                address,
                chain,
                label or f"{chain} ({short_address(address)})",
            )
        )
        self._save()
        self.emit("updated")
        self._wallet_due = 0
        return True, None

    def remove_wallet(self, address_or_id: str) -> bool:
        target = address_or_id.strip() if isinstance(address_or_id, str) else ""
        for wallet in self._wallets:
            if wallet.id == target or wallet.address.lower() == target.lower():
                self._wallets.remove(wallet)
                self._save()
                self.emit("updated")
                return True
        return False

    def toggle_notifications(self) -> bool:
        self._notify_enabled = not self._notify_enabled
        self._saved_notify = True
        self._save()
        self.emit("updated")
        return self._notify_enabled

    def stop(self) -> None:
        self._running = False
        self._generation += 1
        self._in_flight = False
        if self._source:
            GLib.source_remove(self._source)
            self._source = 0

    def _save(self):
        payload = {
            "currency": self._currency,
            "notify_enabled": self._notify_enabled,
            "rates": self._rates,
            "wallets": [asdict(w) for w in self._wallets],
            "price_history": {a.id: a.history for a in self._assets},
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
        if data.get("currency") in CURRENCIES:
            self._currency = data["currency"]
            self._saved_currency = True
        if isinstance(data.get("notify_enabled"), bool):
            self._notify_enabled = data["notify_enabled"]
            self._saved_notify = True
        rates = data.get("rates")
        if isinstance(rates, dict):
            for currency in ("cny", "eur"):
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
        wallets = data.get("wallets")
        if not isinstance(wallets, list):
            return
        seen = set()
        for entry in wallets:
            if not isinstance(entry, dict):
                continue
            address, chain = entry.get("address"), entry.get("chain")
            if (
                not isinstance(address, str)
                or chain not in ("BTC", "ETH", "SOL")
                or detect_chain(address) != chain
                or address.lower() in seen
            ):
                continue
            wid, label = entry.get("id"), entry.get("label")
            balance = _number(entry.get("balance"))
            tx = entry.get("tx_count")
            if (
                not isinstance(wid, str)
                or not wid
                or not isinstance(label, str)
                or balance is None
                or balance < 0
            ):
                continue
            if tx is not None and (
                not isinstance(tx, int) or isinstance(tx, bool) or tx < 0
            ):
                continue
            initialized = entry.get("initialized") is True
            checked = entry.get("last_checked")
            self._wallets.append(
                WatchedWallet(
                    wid,
                    address,
                    chain,
                    label,
                    balance,
                    None,
                    tx,
                    initialized,
                    checked if isinstance(checked, str) else "--",
                )
            )
            seen.add(address.lower())
