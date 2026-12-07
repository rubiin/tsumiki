import unittest

from services.ai_usage import (
    Balance,
    ProviderUsage,
    UsageEntry,
    clamp_percent,
    format_money,
    format_percent,
    format_reset,
    label_fields,
    parse_antigravity_usage,
    parse_claude_usage,
    parse_codex_usage,
    parse_copilot_usage,
    parse_deepseek_usage,
    parse_grok_usage,
    parse_kimi_usage,
    parse_mistral_usage,
    parse_opencode_usage,
    parse_openrouter_usage,
    parse_timestamp,
    parse_zai_usage,
    provider_percent,
    render_label_format,
)


def usage(provider_id: str, percent: float, **kwargs) -> ProviderUsage:
    return ProviderUsage(
        id=provider_id,
        label=provider_id.title(),
        status="ok",
        entries=[UsageEntry(name="Primary", percent_used=percent)],
        **kwargs,
    )


class RenderingTest(unittest.TestCase):
    """Rendering tests."""

    def test_percent_clamps_and_formats(self):
        self.assertEqual(clamp_percent(-3), 0)
        self.assertEqual(clamp_percent(103), 100)
        self.assertEqual(clamp_percent("42.4"), 42.4)
        self.assertEqual(clamp_percent("nope"), 0)
        self.assertEqual(format_percent(42.4), "42%")
        self.assertEqual(format_percent(42.5), "43%")
        self.assertEqual(format_percent(None), "—")

    def test_safe_label_format_with_provider_and_aggregate_fields(self):
        fields = label_fields(
            {
                "claude": usage("claude", 42),
                "codex": usage("codex", 75),
                "copilot": ProviderUsage(
                    id="copilot", label="Copilot", status="unavailable"
                ),
            }
        )

        rendered = render_label_format(
            "{claude} {codex} {copilot} {worst} {worst_provider} {gemini} {{x}}",
            fields,
        )

        self.assertIn("42%", rendered)
        self.assertIn("75%", rendered)
        self.assertIn("—", rendered)
        self.assertIn("75%", rendered)
        self.assertIn("Codex", rendered)
        self.assertIn("{x}", rendered)
        self.assertNotIn("{gemini}", rendered)
        self.assertNotIn("{claude}", rendered)

    def test_invalid_or_empty_format_cannot_crash(self):
        self.assertEqual(render_label_format("", {"claude": "42%"}), "")
        self.assertEqual(render_label_format("{claude", {"claude": "42%"}), "{claude")
        self.assertEqual(render_label_format("{claude!x}", {"claude": "42%"}), "")
        self.assertEqual(render_label_format("{claude}", None), "")

    def test_openrouter_percent_uses_purchased_and_used_balance(self):
        provider = ProviderUsage(
            id="openrouter",
            label="OpenRouter",
            status="ok",
            balances=[Balance(currency="USD", total=75, purchased=100, used=25)],
        )
        self.assertEqual(provider_percent(provider), 25)
        self.assertIsNone(provider_percent(ProviderUsage("x", "X", "ok")))
        self.assertIsNone(provider_percent(None))

    def test_reset_rendering(self):
        now = 1_700_000_000
        self.assertEqual(format_reset(0, now=now), "Reset time unavailable")
        self.assertEqual(format_reset(now - 1, now=now), "Resets now")
        self.assertEqual(
            format_reset(now + 3720, now=now, countdown=True), "Resets in 1h 2m"
        )
        self.assertTrue(format_reset(now + 3600, now=now).startswith("Resets "))

    def test_money_rendering(self):
        self.assertEqual(format_money(1.2, "USD"), "$1.20")
        self.assertEqual(format_money(1.2, "EUR"), "€1.20")
        self.assertEqual(format_money("bad", "USD"), "--")
        self.assertEqual(format_money(1.2, "SEK"), "1.20 SEK")

    def test_timestamp_accepts_seconds_milliseconds_and_iso(self):
        self.assertEqual(parse_timestamp(1_700_000_000), 1_700_000_000)
        self.assertEqual(parse_timestamp(1_700_000_000_000), 1_700_000_000)
        self.assertEqual(parse_timestamp("1700000000"), 1_700_000_000)
        self.assertEqual(parse_timestamp("2023-11-14T22:13:20Z"), 1_700_000_000)
        self.assertEqual(parse_timestamp("2023-11-14"), 1_699_920_000)
        self.assertEqual(parse_timestamp("nonsense"), 0)


class ProviderParserTest(unittest.TestCase):
    """Provider payload parser tests."""

    def test_claude_limits_and_legacy_windows(self):
        parsed = parse_claude_usage(
            {
                "limits": [
                    {"kind": "session", "percent": 20, "resets_at": 1_700_000_000},
                    {"kind": "weekly_all", "percent": 40, "resets_at": 1_700_000_000},
                    {
                        "kind": "weekly_scoped",
                        "percent": 60,
                        "scope": {"model": {"display_name": "Sonnet"}},
                        "resets_at": 1_700_000_000,
                    },
                ]
            }
        )
        self.assertEqual(parsed.status, "ok")
        self.assertEqual(
            [e.name for e in parsed.entries], ["5h", "Weekly", "Weekly Sonnet"]
        )
        self.assertEqual(provider_percent(parsed), 60)

        legacy = parse_claude_usage(
            {
                "five_hour": {"utilization": 12, "resets_at": 1_700_000_000},
                "seven_day": {"utilization": 34, "resets_at": 1_700_000_000},
            }
        )
        self.assertEqual([e.percent_used for e in legacy.entries], [12, 34])

    def test_codex_windows_credits_and_code_review(self):
        parsed = parse_codex_usage(
            {
                "plan_type": "pro",
                "rate_limit": {
                    "primary_window": {
                        "used_percent": 25,
                        "limit_window_seconds": 18_000,
                        "reset_at": 1_700_000_000,
                    },
                    "secondary_window": {
                        "used_percent": 50,
                        "limit_window_seconds": 604_800,
                        "reset_at": 1_700_000_000,
                    },
                },
                "code_review_rate_limit": {
                    "primary_window": {"used_percent": 75, "reset_at": 1_700_000_000}
                },
                "credits": {"has_credits": True, "balance": "4"},
                "spend_control": {
                    "individual_limit": {
                        "remaining_percent": 80,
                        "reset_at": 1_700_000_000,
                    }
                },
            },
            now=1_699_999_000,
        )
        names = [e.name for e in parsed.entries]
        self.assertEqual(names, ["5h", "Weekly", "Code Review", "Credits"])
        self.assertEqual(parsed.plan, "pro")
        self.assertEqual([e.percent_used for e in parsed.entries], [25, 50, 75, 20])
        self.assertTrue(parsed.extra["credits"]["has_credits"])

    def test_copilot_snapshot_counts_and_reset(self):
        parsed = parse_copilot_usage(
            {
                "copilot_plan": "pro",
                "quota_reset_date_utc": "2023-11-14T22:13:20Z",
                "quota_snapshots": {
                    "premium_interactions": {
                        "entitlement": 50,
                        "remaining": 25,
                        "percent_remaining": 50,
                    },
                    "chat": {"unlimited": True},
                    "completions": {"has_quota": False},
                },
            }
        )
        self.assertEqual(len(parsed.entries), 1)
        self.assertEqual(parsed.entries[0].name, "Premium Requests")
        self.assertEqual(parsed.entries[0].percent_used, 50)
        self.assertEqual(parsed.entries[0].reset_at, 1_700_000_000)
        self.assertEqual(parsed.plan, "pro")

    def test_opencode_windows(self):
        parsed = parse_opencode_usage(
            {
                "usage": {
                    "rolling": {
                        "percent": 10,
                        "resetsAt": 1_700_000_000,
                        "status": "ok",
                    },
                    "weekly": {"percent": 20, "resetsAt": 1_700_000_000},
                    "monthly": {"percent": 30, "resetsAt": 1_700_000_000},
                }
            }
        )
        self.assertEqual(
            [e.name for e in parsed.entries], ["Rolling", "Weekly", "Monthly"]
        )
        self.assertEqual(provider_percent(parsed), 30)

    def test_zai_percent_and_reset(self):
        parsed = parse_zai_usage(
            {
                "success": True,
                "code": 200,
                "data": {
                    "level": "pro",
                    "limits": [
                        {
                            "type": "TOKENS_LIMIT",
                            "usage": 1000,
                            "currentValue": 250,
                            "nextResetTime": 1_700_000_000_000,
                        }
                    ],
                },
            }
        )
        self.assertEqual(parsed.entries[0].percent_used, 25)
        self.assertEqual(parsed.entries[0].reset_at, 1_700_000_000)
        self.assertEqual(parsed.plan, "pro")

    def test_kimi_current_and_legacy_windows(self):
        parsed = parse_kimi_usage(
            {
                "usages": {
                    "limit_5h": {"used_ratio": 0.4, "reset_time": 1_700_000_000},
                    "limit_7d": {"used_ratio": 0.5, "reset_time": 1_700_000_000},
                    "limit_month_total": {"used_ratio": 0.6},
                    "limit_month_code": {"used_ratio": 0.7},
                },
                "user": {"membership": {"level": "LEVEL_PRO"}},
            }
        )
        self.assertEqual(
            [e.name for e in parsed.entries],
            ["5h", "Weekly", "Monthly", "Monthly Code"],
        )
        self.assertEqual(provider_percent(parsed), 70)
        self.assertEqual(parsed.plan, "pro")

    def test_deepseek_balances(self):
        parsed = parse_deepseek_usage(
            {
                "is_available": True,
                "balance_infos": [
                    {
                        "currency": "CNY",
                        "total_balance": "10.5",
                        "granted_balance": "1",
                        "topped_up_balance": "9.5",
                    }
                ],
            }
        )
        self.assertTrue(parsed.extra["is_available"])
        self.assertEqual(parsed.balances[0].currency, "CNY")
        self.assertEqual(parsed.balances[0].total, 10.5)
        self.assertEqual(parsed.balances[0].granted, 1)
        self.assertEqual(parsed.balances[0].topped_up, 9.5)

    def test_openrouter_credits(self):
        parsed = parse_openrouter_usage(
            {"data": {"total_credits": 100, "total_usage": 25}}
        )
        balance = parsed.balances[0]
        self.assertEqual(balance.currency, "USD")
        self.assertEqual(balance.total, 75)
        self.assertEqual(balance.purchased, 100)
        self.assertEqual(balance.used, 25)
        self.assertEqual(provider_percent(parsed), 25)

    def test_mistral_budgets_and_plan(self):
        parsed = parse_mistral_usage(
            {
                "api_budget": {
                    "initial_budget": 100,
                    "usage_percentage": 33.4,
                    "reset_at": 1_700_000_000,
                    "currency": "USD",
                    "payg_enabled": True,
                },
                "vibe_budget": {
                    "initial_budget": 50,
                    "usage_percentage": 12,
                    "reset_at": 1_700_000_000,
                },
            },
            subscription={"plan_name": "INDIVIDUAL"},
        )
        self.assertEqual([e.name for e in parsed.entries], ["API", "Vibe"])
        self.assertEqual(parsed.entries[0].percent_used, 33.4)
        self.assertIn("Pay-as-you-go enabled", parsed.entries[0].details)
        self.assertEqual(parsed.plan, "Pro")

    def test_grok_percent_and_on_demand(self):
        parsed = parse_grok_usage(
            {
                "config": {
                    "creditUsagePercent": 44.5,
                    "currentPeriod": {"end": 1_700_000_000},
                    "isUnifiedBillingUser": True,
                }
            }
        )
        self.assertEqual(parsed.entries[0].percent_used, 44.5)
        self.assertEqual(parsed.entries[0].reset_at, 1_700_000_000)
        self.assertEqual(parsed.plan, "SuperGrok")

        on_demand = parse_grok_usage(
            {"config": {"onDemandCap": {"val": 200}, "onDemandUsed": {"val": 50}}}
        )
        self.assertEqual(on_demand.entries[0].percent_used, 25)
        self.assertEqual(on_demand.entries[0].kind, "on_demand")

    def test_antigravity_buckets_sort_and_percent(self):
        parsed = parse_antigravity_usage(
            {
                "groups": [
                    {
                        "buckets": [
                            {
                                "bucketId": "gemini-weekly",
                                "remainingFraction": 0.75,
                                "resetTime": 1_700_000_000,
                            },
                            {
                                "bucketId": "gemini-5h",
                                "remainingFraction": 0.25,
                                "resetTime": 1_700_000_000,
                            },
                            {"bucketId": "3p-5h", "remainingFraction": 0.5},
                            {"disabled": True, "bucketId": "x", "remainingFraction": 1},
                        ]
                    }
                ]
            }
        )
        self.assertEqual(
            [e.name for e in parsed.entries[:2]],
            ["Gemini - 5 hour limit", "Gemini - Weekly limit"],
        )
        self.assertEqual(parsed.entries[0].percent_used, 75)
        self.assertEqual(parsed.entries[0].reset_at, 1_700_000_000)

    def test_malformed_payload_returns_error_not_raise(self):
        for parser in (
            parse_claude_usage,
            parse_codex_usage,
            parse_copilot_usage,
            parse_opencode_usage,
            parse_zai_usage,
            parse_kimi_usage,
            parse_deepseek_usage,
            parse_openrouter_usage,
            parse_mistral_usage,
            parse_grok_usage,
            parse_antigravity_usage,
        ):
            with self.subTest(parser=parser.__name__):
                result = parser({"nonsense": True})
                self.assertEqual(result.status, "error")
                self.assertTrue(result.error)


if __name__ == "__main__":
    unittest.main()
