from __future__ import annotations

import os
import time
from datetime import datetime
from typing import Any

from fabric.utils import GLib, Gtk
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.flowbox import FlowBox
from fabric.widgets.image import Image
from fabric.widgets.label import Label
from fabric.widgets.scrolledwindow import ScrolledWindow

from services.ai_usage import (
    PROVIDER_LABELS,
    PROVIDERS,
    UNAVAILABLE_VALUE,
    Balance,
    ProviderUsage,
    UsageEntry,
    ai_usage_service,
    clamp_percent,
    clamp_refresh_interval,
    expire_passed_windows,
    format_money,
    format_percent,
    format_reset,
    label_fields,
    render_label_format,
)
from shared.mixins import PopoverMixin
from shared.widget_container import ButtonWidget
from utils.constants import ASSETS_DIR
from utils.functions import get_defaults, safe_disconnect

_AI_USAGE_DEFAULTS = get_defaults("widgets.ai_usage", {})
_AI_USAGE_ICON_DIR = os.path.join(ASSETS_DIR, "icons", "ai_usage")

PROVIDER_TAB_LABELS = {
    "claude": "Claude",
    "codex": "Codex",
    "copilot": "Copilot",
    "opencode": "OpenCode",
    "zai": "Z.ai",
    "kimi": "Kimi",
    "deepseek": "DeepSeek",
    "openrouter": "OpenRouter",
    "mistral": "Mistral",
    "grok": "Grok",
    "antigravity": "Antigravity",
}

PROVIDER_TITLES = {
    "claude": "Claude",
    "codex": "Codex",
    "copilot": "GitHub Copilot",
    "opencode": "OpenCode Go",
    "zai": "Z.ai Coding Plan",
    "kimi": "Kimi Code",
    "deepseek": "DeepSeek API balance",
    "openrouter": "OpenRouter credit balance",
    "mistral": "Mistral",
    "grok": "Grok",
    "antigravity": "Antigravity",
}


def provider_message(provider: ProviderUsage | None, *, loading: bool = False) -> str:
    if loading:
        return "Loading..."
    if provider is None:
        return "No usage data."
    if provider.error:
        return provider.error
    if provider.status == "unavailable":
        return "No usage data."
    if provider.status == "error":
        return "Could not read usage data."
    return "No quota windows for this account."


def remaining_percent(percent_used: Any) -> float:
    """Mirror the quota dashboards by showing what is left, not what is spent."""
    return 100 - clamp_percent(percent_used)


def provider_title(provider_id: str, provider: ProviderUsage | None = None) -> str:
    title = PROVIDER_TITLES.get(
        provider_id, PROVIDER_LABELS.get(provider_id, provider_id.title())
    )
    plan = (provider.plan or "").strip() if provider else ""
    if plan and provider_id not in ("antigravity", "deepseek", "openrouter"):
        title += f" ({plan[:1].upper() + plan[1:]})"
    return title


def limit_label(provider_id: str, entry: UsageEntry) -> str:
    name = entry.name
    if provider_id == "antigravity":
        parts = name.split(" - ")
        return parts[1] if len(parts) > 1 else name
    if provider_id == "grok":
        if entry.kind == "on_demand":
            return "On-demand spending cap"
        if entry.kind == "plan":
            return "Weekly usage limit"
        return name
    if provider_id == "opencode" and name == "Rolling":
        return "Rolling (5h)"
    if name == "5h":
        return "5 hour usage limit"
    if name in ("Daily", "Today", "24h", "1d", "Today usage", "Daily usage"):
        return "Today usage"
    if name == "Weekly":
        return (
            "Weekly usage limit (all models)"
            if provider_id == "claude"
            else "Weekly usage limit"
        )
    if provider_id == "claude" and name.startswith("Weekly "):
        return f"Weekly usage limit ({name[7:]})"
    if name == "Code Review":
        return "Code review usage limit"
    if provider_id == "codex" and name == "Credits":
        return "Monthly credit limit"
    if provider_id == "zai" and name == "MCP":
        return "Monthly MCP tool calls"
    if provider_id == "kimi" and name == "Monthly Code":
        return "Monthly Kimi Code limit"
    if provider_id == "copilot" and name == "Premium Requests":
        return "Premium request quota"
    if provider_id == "mistral" and name == "API":
        return "Monthly API budget"
    if provider_id == "mistral" and name == "Vibe":
        return "Monthly Vibe Code budget"
    return name + " usage limit"


def find_usage_entry(provider: ProviderUsage | None, window: str) -> UsageEntry | None:
    if provider is None or provider.status != "ok":
        return None

    daily_names = {"daily", "today", "daily usage", "today usage", "24h", "1d"}
    weekly_names = {
        "weekly",
        "weekly usage",
        "weekly limit",
        "weekly all",
        "7d",
        "1w",
    }
    for entry in provider.entries:
        name = entry.name.strip().lower()
        if window == "daily":
            if name in daily_names or name.startswith("daily "):
                return entry
        elif (
            name in weekly_names
            or name.startswith("weekly ")
            or name.endswith(" - weekly limit")
        ):
            return entry
    return None


def quota_value(provider: ProviderUsage | None, window: str) -> str:
    entry = find_usage_entry(provider, window)
    if entry is None:
        return UNAVAILABLE_VALUE
    return format_percent(remaining_percent(entry.percent_used))


def balance_details(provider_id: str, balance: Balance) -> list[str]:
    details: list[str] = []

    def add(label: str, value: float) -> None:
        if value > 0:
            details.append(label + format_money(value, balance.currency))

    if provider_id == "deepseek":
        add("Granted (unexpired): ", balance.granted)
        add("Top-up (paid): ", balance.topped_up)
    elif provider_id == "openrouter":
        add("Purchased: ", balance.purchased)
        add("Used: ", balance.used)
    return details


def usage_rows(provider: ProviderUsage | None) -> list[dict[str, Any]]:
    if provider is None or provider.status != "ok":
        return []

    rows: list[dict[str, Any]] = []
    for entry in provider.entries:
        percent = remaining_percent(entry.percent_used)
        rows.append(
            {
                "pin_key": entry.name,
                "label": limit_label(provider.id, entry),
                "is_balance": False,
                "value": format_percent(percent),
                "suffix": "remaining",
                "percent": percent,
                "reset_at": entry.reset_at,
                "details": list(entry.details),
            }
        )
    rows.extend(
        {
            "pin_key": "balance",
            "label": "Available balance",
            "is_balance": True,
            "value": format_money(balance.total, balance.currency),
            "suffix": "",
            "percent": 0,
            "reset_at": 0,
            "details": balance_details(provider.id, balance),
        }
        for balance in provider.balances
    )
    return rows


def _label(
    text: str, name: str, style_classes: list[str] | None = None, **kwargs
) -> Label:
    kwargs.setdefault("h_align", "start")
    return Label(label=text, name=name, style_classes=style_classes or [], **kwargs)


def _metric_row(label: str, value: str) -> Box:
    row = Box(orientation="h", spacing=4, h_expand=True)
    row.add(
        _label(
            label,
            "ai-usage-metric-label",
            ["ai-usage-metric-label"],
            h_expand=True,
            v_align="center",
        )
    )
    row.add(
        _label(
            value,
            "ai-usage-metric-value",
            ["ai-usage-metric-value"],
            v_align="center",
        )
    )
    return row


def _provider_logo(provider_id: str, size: int) -> Image | Label:
    path = os.path.join(_AI_USAGE_ICON_DIR, f"{provider_id}.svg")
    if os.path.exists(path):
        try:
            return Image(
                image_file=path,
                size=size,
                name="ai-usage-logo",
                h_align="center",
                v_align="center",
            )
        except GLib.Error:
            pass
    return _label(
        PROVIDER_TAB_LABELS.get(provider_id, provider_id[:1].upper()),
        "ai-usage-logo-fallback",
        ["ai-usage-logo-fallback"],
        h_align="center",
        v_align="center",
    )


class AIUsageMenu(Box):
    """Selected-provider AI quota breakdown."""

    def __init__(self, parent=None, **kwargs):
        super().__init__(
            name="ai-usage-menu",
            orientation="v",
            spacing=12,
            **kwargs,
        )
        self._parent = parent
        self._selected_provider = ""
        self._pins: dict[str, set[str]] = {}

        header = Box(orientation="h", spacing=8, name="ai-usage-header")
        header.add(_label("AI Quotas", "ai-usage-title"))
        self.add(header)

        self._tabs = FlowBox(
            row_spacing=6,
            column_spacing=6,
            name="ai-usage-tabs",
            h_expand=True,
        )
        self._tabs.set_selection_mode(Gtk.SelectionMode.NONE)
        self._tabs.set_homogeneous(True)
        self._tabs.set_min_children_per_line(4)
        self._tabs.set_max_children_per_line(8)
        self._tabs.set_size_request(400, -1)
        self.add(self._tabs)

        self._content = Box(orientation="v", name="ai-usage-content")
        self.add(
            ScrolledWindow(
                child=self._content,
                name="ai-usage-scroll",
                min_content_size=(400, 220),
                max_content_size=(400, 560),
                h_scrollbar_policy="never",
                v_scrollbar_policy="automatic",
                h_expand=True,
                v_expand=True,
            )
        )
        self.render()

    def _config(self) -> dict:
        return self._parent.config if self._parent else {}

    def _show_reset(self) -> bool:
        return bool(
            self._config().get("show_reset", _AI_USAGE_DEFAULTS.get("show_reset", True))
        )

    def _countdown(self) -> bool:
        return bool(
            self._config().get(
                "reset_countdown", _AI_USAGE_DEFAULTS.get("reset_countdown", False)
            )
        )

    def render(self) -> None:
        providers = self._parent.provider_snapshot() if self._parent else {}
        enabled = self._parent._enabled_providers() if self._parent else list(PROVIDERS)

        if not enabled:
            self._tabs.children = []
            self._content.children = [
                Box(
                    orientation="v",
                    name="ai-usage-card",
                    style_classes=["ai-usage-card"],
                    children=[
                        _label(
                            "No AI providers enabled.",
                            "ai-usage-message",
                            ["ai-usage-message"],
                        )
                    ],
                )
            ]
        else:
            if self._selected_provider not in enabled:
                self._selected_provider = enabled[0]
            self._tabs.children = [
                self._provider_tab(provider_id) for provider_id in enabled
            ]
            self._content.children = [
                self._provider_card(
                    self._selected_provider,
                    providers.get(self._selected_provider),
                    self._show_reset(),
                    self._countdown(),
                )
            ]

        show_all = getattr(self, "show_all", None)
        if show_all:
            show_all()

    def _provider_tab(self, provider_id: str) -> Button:
        selected = provider_id == self._selected_provider
        content = Box(
            orientation="h",
            spacing=6,
            h_align="center",
            v_align="center",
        )
        content.add(_provider_logo(provider_id, 18))
        tab = Button(
            child=content,
            name=f"ai-usage-tab-{provider_id}",
            style_classes=(
                ["ai-usage-tab", "selected"] if selected else ["ai-usage-tab"]
            ),
            size=(38, 30),
            tooltip_text=PROVIDER_TAB_LABELS.get(provider_id, provider_id.title()),
        )
        tab.connect("clicked", lambda *_: self._select_provider(provider_id))
        return tab

    def _select_provider(self, provider_id: str) -> None:
        if provider_id != self._selected_provider:
            self._selected_provider = provider_id
            self.render()

    def _provider_card(
        self,
        provider_id: str,
        provider: ProviderUsage | None,
        show_reset: bool,
        countdown: bool,
    ) -> Box:
        card = Box(
            orientation="v",
            spacing=12,
            name="ai-usage-card",
            style_classes=["ai-usage-card"],
            h_expand=True,
        )
        title_row = Box(orientation="h", spacing=8, h_expand=True)
        title_row.add(
            _label(
                provider_title(provider_id, provider),
                "ai-usage-provider-title",
                ["ai-usage-provider-title"],
                h_expand=True,
                v_align="center",
            )
        )
        refresh = Button(
            child=Image(
                icon_name="view-refresh-symbolic",
                icon_size=16,
                h_align="center",
                v_align="center",
            ),
            name="ai-usage-provider-refresh",
            style_classes=["ai-usage-provider-refresh"],
            size=(30, 30),
            v_align="center",
            tooltip_text="Refresh "
            + PROVIDER_TAB_LABELS.get(provider_id, provider_id.title()),
        )
        refresh.connect("clicked", lambda *_: self._on_refresh(provider_id))
        title_row.add(refresh)
        card.add(title_row)

        notice = self._provider_notice(provider)
        if notice:
            card.add(_label(notice, "ai-usage-notice", ["ai-usage-notice"]))

        summary = Box(
            orientation="h",
            spacing=12,
            name="ai-usage-summary",
            h_expand=True,
        )
        summary.add(_metric_row("Daily usage", quota_value(provider, "daily")))
        summary.add(_metric_row("Weekly usage", quota_value(provider, "weekly")))
        card.add(summary)

        if not provider or provider.status != "ok":
            card.add(
                _label(
                    provider_message(provider, loading=provider is None),
                    "ai-usage-message",
                    ["ai-usage-message"],
                    line_wrap="word",
                )
            )
            return card

        rows = usage_rows(provider)
        if not rows:
            card.add(
                _label(
                    provider_message(provider),
                    "ai-usage-message",
                    ["ai-usage-message"],
                    line_wrap="word",
                )
            )
            return card

        pinned = self._pinned_keys(provider_id, [row["pin_key"] for row in rows])
        for row in rows:
            card.add(
                self._row(
                    provider_id,
                    row,
                    row["pin_key"] in pinned,
                    show_reset,
                    countdown,
                )
            )
        return card

    def _on_refresh(self, provider_id: str) -> None:
        if self._parent:
            self._parent.refresh_provider(provider_id)

    def _provider_notice(self, provider: ProviderUsage | None) -> str:
        if provider is None:
            return ""
        if provider.stale:
            if provider.captured_at:
                updated = (
                    datetime.fromtimestamp(provider.captured_at)
                    .astimezone()
                    .strftime("%H:%M")
                )
                return f"Updated {updated} - may be stale"
            return "Usage data is stale"
        if provider.id == "deepseek":
            if provider.extra.get("is_available") is False:
                return "Insufficient balance for API calls"
            if provider.extra.get("is_available") is not True:
                return "Availability unknown"
        return ""

    def _pinned_keys(self, provider_id: str, keys: list[str]) -> set[str]:
        current = self._pins.get(provider_id)
        if current is None:
            self._pins[provider_id] = set(keys[:1])
        else:
            current.intersection_update(keys)
        return self._pins[provider_id]

    def _toggle_pin(self, provider_id: str, key: str) -> None:
        pinned = self._pins.setdefault(provider_id, set())
        if key in pinned:
            pinned.remove(key)
        else:
            pinned.add(key)
        self.render()

    def _row(
        self,
        provider_id: str,
        row: dict[str, Any],
        pinned: bool,
        show_reset: bool,
        countdown: bool,
    ) -> Box:
        entry = Box(orientation="v", spacing=8, name="ai-usage-entry", h_expand=True)
        top = Box(orientation="h", spacing=12, h_expand=True)
        top.add(_provider_logo(provider_id, 28))

        text = Box(orientation="v", spacing=2, h_expand=True)
        text.add(_label(str(row["label"]), "ai-usage-entry-name"))
        value = Box(orientation="h", spacing=4, h_align="start")
        value.add(_label(str(row["value"]), "ai-usage-entry-value"))
        if row["suffix"]:
            value.add(
                _label(
                    str(row["suffix"]),
                    "ai-usage-entry-suffix",
                    ["ai-usage-entry-suffix"],
                    v_align="end",
                )
            )
        text.add(value)
        for detail in row["details"]:
            text.add(_label(str(detail), "ai-usage-detail"))
        top.add(text)

        pin = Button(
            child=Label(
                label="󰐃",
                name="ai-usage-pin-icon",
                h_align="center",
                v_align="center",
            ),
            name="ai-usage-pin",
            style_classes=["ai-usage-pin", "pinned"] if pinned else ["ai-usage-pin"],
            size=(30, 30),
            tooltip_text="Unpin quota" if pinned else "Pin quota",
        )
        pin.connect("clicked", lambda *_: self._toggle_pin(provider_id, row["pin_key"]))
        top.add(pin)
        entry.add(top)

        if not row["is_balance"]:
            progress = Gtk.ProgressBar(name="ai-usage-progress")
            progress.set_fraction(float(row["percent"]) / 100)
            progress.set_show_text(False)
            progress.set_hexpand(True)
            entry.add(progress)

        if show_reset and row["reset_at"]:
            reset = _label(
                format_reset(row["reset_at"], countdown=countdown),
                "ai-usage-reset",
            )
            reset.set_line_wrap(True)
            entry.add(reset)
        return entry

    def close(self, *_):
        if self._parent:
            self._parent.hide_popover()


class AIUsageWidget(ButtonWidget, PopoverMixin):
    """Panel button rendering configurable AI provider usage."""

    def __init__(self, **kwargs):
        super().__init__(name="ai_usage", **kwargs)
        self._service = ai_usage_service
        self.label_format = self.config.get(
            "label_format", _AI_USAGE_DEFAULTS.get("label_format", "AI {worst}")
        )
        self.add_formatted_label("")
        self._render_pill({})

        if (
            self.config.get("tooltip", _AI_USAGE_DEFAULTS.get("tooltip", True))
            and self.tooltips_enabled
        ):
            self.set_tooltip_text("AI provider usage")

        self._menu: AIUsageMenu | None = None
        self.setup_popover(self._make_popover, connect_clicked=False)
        self.connect("clicked", self._on_clicked)
        self._service_handler = self._service.connect(
            "updated", self._on_service_updated
        )
        self._destroy_handler = self.connect("destroy", self._on_destroy)

        providers = self._enabled_providers()
        interval = clamp_refresh_interval(
            self.config.get(
                "refresh_interval", _AI_USAGE_DEFAULTS.get("refresh_interval", 60)
            )
        )
        self._service.start(interval, providers)

    def _enabled_providers(self) -> list[str]:
        configured = self.config.get("providers", {})
        if not isinstance(configured, dict):
            configured = {}
        return [
            provider_id
            for provider_id in PROVIDERS
            if configured.get(provider_id, True)
        ]

    def _make_popover(self) -> AIUsageMenu:
        self._menu = AIUsageMenu(parent=self)
        return self._menu

    def provider_snapshot(self) -> dict[str, ProviderUsage]:
        enabled = set(self._enabled_providers())
        current = getattr(self._service, "data", {}) or {}
        return {
            provider_id: expire_passed_windows(provider, int(time.time()))
            for provider_id, provider in current.items()
            if provider_id in enabled and isinstance(provider, ProviderUsage)
        }

    def _render_pill(self, data: dict[str, ProviderUsage] | None = None) -> None:
        if data is None:
            data = self.provider_snapshot()
        template = getattr(
            self, "label_format", _AI_USAGE_DEFAULTS.get("label_format", "AI {worst}")
        )
        rendered = render_label_format(template, label_fields(data))
        rendered = " ".join(rendered.split())
        self.panel_label.set_markup(GLib.markup_escape_text(rendered))

    def _on_service_updated(self, *_):
        data = self.provider_snapshot()
        self._render_pill(data)
        if self._menu:
            self._menu.render()
        self._update_tooltip(data)

    def _update_tooltip(self, data: dict[str, ProviderUsage]) -> None:
        if (
            not self.config.get("tooltip", _AI_USAGE_DEFAULTS.get("tooltip", True))
            or not self.tooltips_enabled
        ):
            return
        available = sum(1 for provider in data.values() if provider.status == "ok")
        self.set_tooltip_text(f"AI usage: {available} providers available")

    def _on_clicked(self, *_):
        self.refresh()
        self.show_popover()

    def refresh(self) -> None:
        self._service.refresh(self._enabled_providers())
        if self._menu:
            self._menu.render()

    def refresh_provider(self, provider_id: str) -> None:
        enabled = set(self._enabled_providers())
        if provider_id in enabled:
            self._service.refresh([provider_id])
        if self._menu:
            self._menu.render()

    def _on_destroy(self, *_):
        safe_disconnect(self._service, getattr(self, "_service_handler", None))
        safe_disconnect(self, getattr(self, "_destroy_handler", None))
        self._service.stop()
        self._menu = None
