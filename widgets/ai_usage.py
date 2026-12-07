from __future__ import annotations

import time
from datetime import datetime

from fabric.utils import GLib, Gtk
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.label import Label
from fabric.widgets.scrolledwindow import ScrolledWindow

from services.ai_usage import (
    PROVIDER_LABELS,
    PROVIDERS,
    ProviderUsage,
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
from utils.functions import get_defaults, safe_disconnect

_AI_USAGE_DEFAULTS = get_defaults("widgets.ai_usage", {})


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


def _label(
    text: str, name: str, style_classes: list[str] | None = None, **kwargs
) -> Label:
    return Label(label=text, name=name, style_classes=style_classes or [], **kwargs)


class AIUsageMenu(Box):
    """Scrollable per-provider AI quota breakdown."""

    def __init__(self, parent=None, **kwargs):
        super().__init__(
            name="ai-usage-menu",
            orientation="v",
            spacing=10,
            **kwargs,
        )
        self._parent = parent
        header = Box(orientation="h", spacing=8)
        header.add(_label("AI Usage", "ai-usage-title"))
        refresh = Button(label="Refresh", name="ai-usage-refresh")
        refresh.connect("clicked", self._on_refresh)
        header.add(refresh)
        self.add(header)
        self._content = Box(orientation="v", spacing=12, name="ai-usage-providers")
        self.add(
            ScrolledWindow(
                child=self._content,
                name="ai-usage-scroll",
                min_content_size=(320, 240),
                max_content_size=(460, 560),
                h_scrollbar_policy="never",
                v_scrollbar_policy="automatic",
                h_expand=True,
                v_expand=True,
            )
        )
        self.render()

    def _config(self) -> dict:
        return self._parent.config if self._parent else {}

    def _on_refresh(self, *_):
        if self._parent:
            self._parent.refresh()

    def render(self) -> None:
        providers = self._parent.provider_snapshot() if self._parent else {}
        enabled = self._parent._enabled_providers() if self._parent else list(PROVIDERS)
        show_reset = bool(
            self._config().get("show_reset", _AI_USAGE_DEFAULTS.get("show_reset", True))
        )
        countdown = bool(
            self._config().get(
                "reset_countdown", _AI_USAGE_DEFAULTS.get("reset_countdown", False)
            )
        )
        sections = [
            self._provider_section(
                provider_id, providers.get(provider_id), show_reset, countdown
            )
            for provider_id in enabled
        ]
        self._content.children = sections
        show_all = getattr(self, "show_all", None)
        if show_all:
            show_all()

    def _provider_section(
        self,
        provider_id: str,
        provider: ProviderUsage | None,
        show_reset: bool,
        countdown: bool,
    ) -> Box:
        section = Box(
            orientation="v", spacing=5, name=f"ai-usage-provider-{provider_id}"
        )
        title = PROVIDER_LABELS[provider_id]
        if provider and provider.plan:
            title += f" ({provider.plan})"
        section.add(
            _label(
                title,
                "ai-usage-provider-title",
                style_classes=["ai-usage-provider-title"],
            )
        )

        if provider and provider.stale:
            section.add(_label("Stale data; may not be current.", "ai-usage-stale"))
        if provider and provider.captured_at:
            updated = (
                datetime.fromtimestamp(provider.captured_at)
                .astimezone()
                .strftime("%H:%M:%S")
            )
            section.add(_label(f"Updated {updated}", "ai-usage-updated"))

        if not provider or provider.status != "ok":
            message = provider_message(provider, loading=provider is None)
            section.add(
                _label(
                    message,
                    "ai-usage-message",
                    style_classes=["ai-usage-message"],
                    line_wrap="word",
                )
            )
            return section

        if provider.id == "deepseek":
            if provider.extra.get("is_available") is False:
                section.add(
                    _label("Insufficient balance for API calls", "ai-usage-notice")
                )
            elif provider.extra.get("is_available") is not True:
                section.add(_label("Availability unknown", "ai-usage-notice"))

        if provider.entries:
            normalized = expire_passed_windows(provider, int(time.time()))
            for entry in normalized.entries:
                percent = clamp_percent(entry.percent_used)
                row = Box(orientation="v", spacing=3, name="ai-usage-entry")
                heading = Box(orientation="h", spacing=8)
                heading.add(_label(entry.name, "ai-usage-entry-name"))
                value = _label(
                    format_percent(percent) + " used", "ai-usage-entry-value"
                )
                heading.add(value)
                row.add(heading)
                progress = Gtk.ProgressBar()
                progress.set_fraction(percent / 100)
                progress.set_hexpand(True)
                row.add(progress)
                for detail in entry.details:
                    row.add(_label(detail, "ai-usage-detail"))
                if show_reset:
                    reset = _label(
                        format_reset(entry.reset_at, countdown=countdown),
                        "ai-usage-reset",
                    )
                    reset.set_line_wrap(True)
                    row.add(reset)
                section.add(row)
        elif provider.balances:
            for balance in provider.balances:
                row = Box(orientation="v", spacing=3, name="ai-usage-balance")
                row.add(_label("Available balance", "ai-usage-entry-name"))
                row.add(
                    _label(
                        format_money(balance.total, balance.currency),
                        "ai-usage-entry-value",
                    )
                )
                if provider.id == "deepseek":
                    if balance.granted > 0:
                        row.add(
                            _label(
                                "Granted (unexpired): "
                                + format_money(balance.granted, balance.currency),
                                "ai-usage-detail",
                            )
                        )
                    if balance.topped_up > 0:
                        row.add(
                            _label(
                                "Top-up (paid): "
                                + format_money(balance.topped_up, balance.currency),
                                "ai-usage-detail",
                            )
                        )
                elif provider.id == "openrouter":
                    if balance.purchased > 0:
                        row.add(
                            _label(
                                "Purchased: "
                                + format_money(balance.purchased, balance.currency),
                                "ai-usage-detail",
                            )
                        )
                    if balance.used > 0:
                        row.add(
                            _label(
                                "Used: " + format_money(balance.used, balance.currency),
                                "ai-usage-detail",
                            )
                        )
                section.add(row)
        else:
            section.add(
                _label(provider_message(provider), "ai-usage-message", line_wrap="word")
            )
        return section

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

    def _on_destroy(self, *_):
        safe_disconnect(self._service, getattr(self, "_service_handler", None))
        safe_disconnect(self, getattr(self, "_destroy_handler", None))
        self._service.stop()
        self._menu = None
