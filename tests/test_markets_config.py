import json
import tomllib
import unittest
from pathlib import Path

from services.markets import COIN_CURRENCIES, COINS, EXCHANGE_CURRENCIES
from tests.helpers import make_tsumiki_config
from utils.config import TsumikiConfig

ROOT = Path(__file__).resolve().parents[1]


class MarketsConfigTest(unittest.TestCase):
    """Markets defaults, schema registration, and opt-in examples."""

    def tearDown(self):
        TsumikiConfig.reset_instance()

    def test_defaults_merge_and_override(self):
        TsumikiConfig.reset_instance()
        config = make_tsumiki_config(
            parsed_data={
                "widgets": {
                    "markets": {
                        "coin_currency": "eur",
                        "exchange_currency": "npr",
                        "label_currency": "gbp",
                    }
                }
            }
        ).config
        self.assertEqual(config["widgets"]["markets"]["coin_currency"], "eur")
        self.assertEqual(config["widgets"]["markets"]["exchange_currency"], "npr")
        self.assertEqual(config["widgets"]["markets"]["label_currency"], "gbp")
        self.assertEqual(config["widgets"]["markets"]["symbol"], "BTC")
        self.assertNotIn("currency", config["widgets"]["markets"])
        self.assertEqual(config["widgets"]["markets"]["interval"], 60)
        self.assertEqual(
            config["widgets"]["markets"]["label_format"],
            "{symbol} {price} {change}",
        )
        self.assertNotIn("wallet_interval", config["widgets"]["markets"])
        self.assertNotIn("notify_tx", config["widgets"]["markets"])
        self.assertNotIn("markets", config["modules"])

    def test_schema_registers_all_widget_enums_and_bounds(self):
        schema = json.loads((ROOT / "tsumiki.schema.json").read_text())
        enums = []

        def visit(value):
            if isinstance(value, dict):
                if (
                    "enum" in value
                    and isinstance(value["enum"], list)
                    and "weather" in value["enum"]
                ):
                    enums.append(value["enum"])
                for child in value.values():
                    visit(child)
            elif isinstance(value, list):
                for child in value:
                    visit(child)

        visit(schema)
        self.assertGreaterEqual(len(enums), 5)
        self.assertTrue(all("markets" in enum for enum in enums))
        fields = schema["properties"]["widgets"]["properties"]["markets"]["properties"]
        self.assertEqual(
            (fields["interval"]["minimum"], fields["interval"]["maximum"]), (30, 600)
        )
        self.assertEqual(fields["coin_currency"]["enum"], list(COIN_CURRENCIES))
        self.assertEqual(fields["label_currency"]["enum"], list(COIN_CURRENCIES))
        self.assertEqual(
            fields["exchange_currency"]["enum"],
            [code.lower() for code in EXCHANGE_CURRENCIES],
        )
        self.assertNotIn("currency", fields)
        coin_symbols = [coin[1] for coin in COINS]
        currency_symbols = [code.upper() for code in COIN_CURRENCIES]
        lowercase_symbols = [code.lower() for code in COIN_CURRENCIES]
        expected_symbols = list(
            dict.fromkeys([*coin_symbols, *currency_symbols, *lowercase_symbols])
        )
        self.assertEqual(fields["symbol"]["enum"], expected_symbols)
        self.assertEqual(fields["symbol"]["default"], "BTC")
        self.assertEqual(
            coin_symbols,
            ["BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "USDT", "USDC"],
        )
        self.assertIn("label_format", fields)
        self.assertNotIn("widget_coin", fields)
        self.assertNotIn("wallet_interval", fields)
        self.assertNotIn("notify_tx", fields)

    def test_examples_are_opt_in(self):
        valid_symbols = {
            *(coin[1] for coin in COINS),
            *(code.upper() for code in COIN_CURRENCIES),
        }
        for path in ("config.toml", "example/config.toml"):
            with self.subTest(path=path):
                config = tomllib.loads((ROOT / path).read_text())
                markets = config["widgets"]["markets"]
                self.assertEqual(
                    markets["label_format"],
                    "{symbol} {price} {change}",
                )
                self.assertIn(str(markets["symbol"]).upper(), valid_symbols)
                self.assertEqual(markets["coin_currency"], "usd")
                self.assertIn(
                    markets["label_currency"],
                    [code.lower() for code in COIN_CURRENCIES],
                )
                self.assertIn(
                    markets["exchange_currency"],
                    [code.lower() for code in EXCHANGE_CURRENCIES],
                )
                self.assertNotIn("currency", markets)
                self.assertNotIn("widget_coin", markets)
                self.assertNotIn("markets", config["modules"])

        example = tomllib.loads((ROOT / "example/config.toml").read_text())
        for key in ("left_section", "middle_section", "right_section"):
            self.assertNotIn("markets", example["layout"][key])
