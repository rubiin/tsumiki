import unittest

from services.ai_usage import ProviderUsage, UsageEntry
from widgets.ai_usage import AIUsageMenu, AIUsageWidget, provider_message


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

    def test_provider_section_builds_without_display_data(self):
        menu = AIUsageMenu.__new__(AIUsageMenu)
        section = menu._provider_section(
            "claude", None, show_reset=True, countdown=False
        )
        self.assertEqual(section.get_name(), "ai-usage-provider-claude")

    def test_provider_message_states(self):
        self.assertEqual(provider_message(None, loading=True), "Loading...")
        self.assertEqual(provider_message(None), "No usage data.")
        provider = ProviderUsage(
            id="claude", label="Claude", status="error", error="No login"
        )
        self.assertEqual(provider_message(provider), "No login")


if __name__ == "__main__":
    unittest.main()
