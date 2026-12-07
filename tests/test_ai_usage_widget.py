import unittest

from services.ai_usage import Balance, ProviderUsage, UsageEntry, format_percent
from widgets.ai_usage import (
    AIUsageMenu,
    AIUsageWidget,
    limit_label,
    provider_message,
    provider_title,
    quota_value,
    remaining_percent,
    usage_rows,
)


class Label:
    """Capture rendered markup."""

    def __init__(self):
        self.markup = None

    def set_markup(self, markup):
        self.markup = markup


class WidgetRenderingTest(unittest.TestCase):
    """Widget rendering tests without requiring a display."""

    def test_pill_uses_label_format_safe_fields_and_markup_escape(self):
        widget = AIUsageWidget.__new__(AIUsageWidget)
        widget.panel_label = Label()
        widget.label_format = "AI & {claude} {unknown}"
        widget._service_data = {
            "claude": ProviderUsage(
                id="claude",
                label="Claude",
                status="ok",
                entries=[UsageEntry("5h", 42)],
            )
        }

        widget._render_pill(widget._service_data)

        self.assertEqual(widget.panel_label.markup, "AI &amp; 42%")

    def test_enabled_provider_filtering(self):
        widget = AIUsageWidget.__new__(AIUsageWidget)
        widget.config = {
            "providers": {
                "claude": True,
                "codex": False,
                "copilot": True,
                "unknown": True,
            }
        }
        self.assertIn("claude", widget._enabled_providers())
        self.assertNotIn("codex", widget._enabled_providers())
        self.assertNotIn("unknown", widget._enabled_providers())
        self.assertIn("deepseek", widget._enabled_providers())

    def test_refresh_provider_refreshes_only_selected_model(self):
        calls = []

        class Service:
            def refresh(self, providers):
                calls.append(providers)

        widget = AIUsageWidget.__new__(AIUsageWidget)
        widget.config = {}
        widget._service = Service()
        widget._menu = None

        widget.refresh_provider("claude")

        self.assertEqual(calls, [["claude"]])

    def test_refresh_provider_skips_disabled_model(self):
        calls = []

        class Service:
            def refresh(self, providers):
                calls.append(providers)

        widget = AIUsageWidget.__new__(AIUsageWidget)
        widget.config = {"providers": {"claude": False}}
        widget._service = Service()
        widget._menu = None

        widget.refresh_provider("claude")

        self.assertEqual(calls, [])

    def test_card_refresh_button_delegates_to_provider_refresh(self):
        calls = []

        class Parent:
            def refresh_provider(self, provider_id):
                calls.append(provider_id)

        menu = AIUsageMenu.__new__(AIUsageMenu)
        menu._parent = Parent()

        menu._on_refresh("claude")

        self.assertEqual(calls, ["claude"])

    def test_provider_message_states(self):
        self.assertEqual(provider_message(None, loading=True), "Loading...")
        self.assertEqual(provider_message(None), "No usage data.")
        provider = ProviderUsage(
            id="claude", label="Claude", status="error", error="No login"
        )
        self.assertEqual(provider_message(provider), "No login")

    def test_quota_rows_show_remaining_and_dashboard_labels(self):
        provider = ProviderUsage(
            id="claude",
            label="Claude",
            status="ok",
            plan="max",
            entries=[
                UsageEntry("5h", 38, reset_at=1),
                UsageEntry("Weekly", 61),
            ],
        )

        rows = usage_rows(provider)

        self.assertEqual(provider_title("claude", provider), "Claude (Max)")
        self.assertEqual(rows[0]["label"], "5 hour usage limit")
        self.assertEqual(rows[0]["value"], "62%")
        self.assertEqual(rows[0]["suffix"], "remaining")
        self.assertEqual(rows[1]["label"], "Weekly usage limit (all models)")
        self.assertEqual(rows[1]["value"], "39%")

    def test_today_and_weekly_windows_are_rendered_when_reported(self):
        provider = ProviderUsage(
            id="kimi",
            label="Kimi",
            status="ok",
            entries=[UsageEntry("Daily", 25), UsageEntry("Weekly", 50)],
        )

        rows = usage_rows(provider)
        labels = [row["label"] for row in rows]

        self.assertIn("Today usage", labels)
        self.assertIn("Weekly usage limit", labels)
        self.assertEqual(rows[0]["value"], "75%")
        self.assertEqual(rows[1]["value"], "50%")

    def test_card_quota_values_include_daily_and_weekly(self):
        provider = ProviderUsage(
            id="kimi",
            label="Kimi",
            status="ok",
            entries=[UsageEntry("Daily", 25), UsageEntry("Weekly", 50)],
        )

        self.assertEqual(quota_value(provider, "daily"), "75%")
        self.assertEqual(quota_value(provider, "weekly"), "50%")

    def test_card_quota_values_show_unavailable_when_not_reported(self):
        provider = ProviderUsage(
            id="claude",
            label="Claude",
            status="ok",
            entries=[UsageEntry("5h", 25)],
        )

        self.assertEqual(quota_value(provider, "daily"), "—")
        self.assertEqual(quota_value(provider, "weekly"), "—")

    def test_usage_rows_include_balance_details(self):
        provider = ProviderUsage(
            id="openrouter",
            label="OpenRouter",
            status="ok",
            balances=[Balance("USD", 12.5, purchased=20, used=7.5)],
        )

        rows = usage_rows(provider)

        self.assertTrue(rows[0]["is_balance"])
        self.assertEqual(rows[0]["value"], "$12.50")
        self.assertEqual(rows[0]["details"], ["Purchased: $20.00", "Used: $7.50"])

    def test_special_limit_labels(self):
        self.assertEqual(
            limit_label("opencode", UsageEntry("Rolling", 0)), "Rolling (5h)"
        )
        self.assertEqual(limit_label("kimi", UsageEntry("Daily", 0)), "Today usage")
        self.assertEqual(limit_label("zai", UsageEntry("Today", 0)), "Today usage")
        self.assertEqual(
            limit_label("grok", UsageEntry("Billing", 0, kind="on_demand")),
            "On-demand spending cap",
        )
        self.assertEqual(
            limit_label("antigravity", UsageEntry("Gemini - 5 hour limit", 0)),
            "5 hour limit",
        )

    def test_remaining_percent_rounds_for_display(self):
        self.assertEqual(format_percent(remaining_percent(38)), "62%")
        self.assertEqual(format_percent(remaining_percent(120)), "0%")

    def test_first_quota_is_pinned_by_default(self):
        menu = AIUsageMenu.__new__(AIUsageMenu)
        menu._pins = {}

        pinned = menu._pinned_keys("claude", ["5h", "Weekly"])

        self.assertEqual(pinned, {"5h"})


if __name__ == "__main__":
    unittest.main()
