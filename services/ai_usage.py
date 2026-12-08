import json
import math
import os
import re
import shlex
import shutil
import sqlite3
import string
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fabric.core.service import Signal
from fabric.utils import GLib

from services.base import SingletonService
from utils import process
from utils.constants import HOME_DIR
from utils.functions import get_http_client

PROVIDER_LABELS = {
    "claude": "Claude",
    "codex": "Codex",
    "copilot": "GitHub Copilot",
    "opencode": "OpenCode Go",
    "zai": "Z.ai Coding Plan",
    "kimi": "Kimi Code",
    "deepseek": "DeepSeek API",
    "openrouter": "OpenRouter",
    "mistral": "Mistral",
    "grok": "Grok",
    "antigravity": "Antigravity",
}
PROVIDERS = tuple(PROVIDER_LABELS)
UNAVAILABLE_VALUE = "—"


@dataclass
class UsageEntry:
    """One provider quota window."""

    name: str
    percent_used: float
    reset_at: int = 0
    kind: str = ""
    details: list[str] = field(default_factory=list)


@dataclass
class Balance:
    """Money balance or purchased/used credit totals."""

    currency: str
    total: float
    granted: float = 0
    topped_up: float = 0
    purchased: float = 0
    used: float = 0


@dataclass
class ProviderUsage:
    """Normalized result for one AI provider."""

    id: str
    label: str
    status: str
    reason: str = ""
    error: str = ""
    plan: str | None = None
    entries: list[UsageEntry] = field(default_factory=list)
    balances: list[Balance] = field(default_factory=list)
    captured_at: int = 0
    stale: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float, str)):
        if isinstance(value, str) and not value.strip():
            return None
        try:
            result = float(value)
        except (ValueError, TypeError):
            return None
        return result if math.isfinite(result) else None
    return None


def clamp_percent(value: Any) -> float:
    number = _num(value)
    if number is None:
        return 0
    return min(100, max(0, number))


def format_percent(value: Any) -> str:
    if _num(value) is None:
        return UNAVAILABLE_VALUE
    return f"{math.floor(clamp_percent(value) + 0.5):.0f}%"


def provider_percent(provider: ProviderUsage | None) -> float | None:
    if provider is None or provider.status != "ok":
        return None
    percentages = [clamp_percent(entry.percent_used) for entry in provider.entries]
    if percentages:
        return max(percentages)
    if provider.id == "openrouter":
        for balance in provider.balances:
            if balance.purchased > 0:
                return clamp_percent(balance.used * 100 / balance.purchased)
    return None


def label_fields(data: dict[str, ProviderUsage] | None) -> dict[str, str]:
    data = data or {}
    fields = {provider_id: UNAVAILABLE_VALUE for provider_id in PROVIDERS}
    fields.update({"worst": UNAVAILABLE_VALUE, "worst_provider": "", "available": "0"})
    scored: list[tuple[float, str]] = []
    for provider_id in PROVIDERS:
        provider = data.get(provider_id)
        percent = provider_percent(provider)
        if percent is None:
            continue
        fields[provider_id] = format_percent(percent)
        scored.append((percent, provider_id))
    fields["available"] = str(len(scored))
    if scored:
        percent, provider_id = max(scored, key=lambda item: item[0])
        fields["worst"] = format_percent(percent)
        fields["worst_provider"] = PROVIDER_LABELS[provider_id]
    return fields


class _SafeFormatter(string.Formatter):
    def get_value(self, key: int | str, args: Any, kwargs: dict[str, Any]) -> Any:
        if isinstance(key, int):
            return ""
        return kwargs.get(key, "")

    def get_field(
        self, field_name: str, args: Any, kwargs: dict[str, Any]
    ) -> tuple[Any, str]:
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", field_name):
            return "", field_name
        return kwargs.get(field_name, ""), field_name

    def convert_field(self, value: Any, conversion: str | None) -> Any:
        if conversion is None or conversion == "s":
            return value if conversion is None else str(value)
        if conversion == "r":
            return repr(value)
        if conversion == "a":
            return ascii(value)
        return ""

    def format_field(self, value: Any, format_spec: str) -> str:
        if value == "" and format_spec:
            return ""
        return super().format_field(value, format_spec)


def render_label_format(template: str | None, fields: dict[str, str] | None) -> str:
    """Render named fields safely; unknown fields render empty."""
    if not template:
        return ""
    safe_fields = fields or {}
    try:
        return _SafeFormatter().vformat(template, [], safe_fields)
    except (ValueError, IndexError, KeyError, AttributeError, TypeError):
        return template


def _reset(value: Any) -> int:
    return parse_timestamp(value)


def _name(value: Any) -> str:
    return str(value or "").strip()


def _ok(
    provider_id: str, entries: list[UsageEntry] | None = None, **kwargs
) -> ProviderUsage:
    kwargs.setdefault("captured_at", int(time.time()))
    return ProviderUsage(
        id=provider_id,
        label=PROVIDER_LABELS.get(provider_id, provider_id.title()),
        status="ok",
        entries=entries or [],
        **kwargs,
    )


def _failure(
    provider_id: str,
    message: str,
    *,
    status: str = "error",
    reason: str = "",
    **kwargs,
) -> ProviderUsage:
    kwargs.setdefault("captured_at", int(time.time()))
    return ProviderUsage(
        id=provider_id,
        label=PROVIDER_LABELS.get(provider_id, provider_id.title()),
        status=status,
        reason=reason,
        error=message,
        **kwargs,
    )


def parse_timestamp(value: Any) -> int:
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            return 0
        seconds = value / 1000 if value >= 100_000_000_000 else value
        return max(0, int(seconds))
    if not isinstance(value, str) or not value.strip():
        return 0
    text = value.strip()
    if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", text):
        return parse_timestamp(float(text))
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            parsed = datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
        else:
            iso_text = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
            parsed = datetime.fromisoformat(iso_text)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
        return max(0, int(parsed.timestamp()))
    except (ValueError, OverflowError, OSError):
        return 0


def _countdown(reset_at: int, now: int) -> str:
    seconds = max(0, reset_at - now)
    days, remainder = divmod(seconds, 86_400)
    hours, remainder = divmod(remainder, 3_600)
    minutes, _ = divmod(remainder, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def format_reset(
    reset_at: Any, *, now: int | None = None, countdown: bool = False
) -> str:
    reset_at = (
        _reset(reset_at) if isinstance(reset_at, str) else int(_num(reset_at) or 0)
    )
    if reset_at <= 0:
        return "Reset time unavailable"
    current = int(datetime.now().timestamp()) if now is None else now
    if reset_at <= current:
        return "Resets now"
    if countdown:
        return "Resets in " + _countdown(reset_at, current)
    reset_dt = datetime.fromtimestamp(reset_at).astimezone()
    today = datetime.fromtimestamp(current).astimezone().date()
    if reset_dt.date() == today:
        return "Resets " + reset_dt.strftime("%H:%M")
    return "Resets " + reset_dt.strftime("%b %d, %Y %H:%M")


def format_money(value: Any, currency: str | None = "") -> str:
    amount = _num(value)
    if amount is None:
        return "--"
    rendered = f"{amount:.2f}"
    code = (currency or "").upper()
    if code == "USD":
        return "$" + rendered
    if code == "EUR":
        return "€" + rendered
    if code == "CNY":
        return "¥" + rendered
    if code:
        return f"{rendered} {code}"
    return rendered


def parse_claude_usage(payload: Any) -> ProviderUsage:
    provider_id = "claude"
    if not isinstance(payload, dict):
        return _failure(provider_id, "Could not parse Claude usage response.")
    entries: list[UsageEntry] = []
    limits = payload.get("limits")
    if isinstance(limits, list) and limits:
        for item in limits:
            if not isinstance(item, dict) or _num(item.get("percent")) is None:
                continue
            kind = _name(item.get("kind")) or "Limit"
            if kind == "session":
                name = "5h"
            elif kind == "weekly_all":
                name = "Weekly"
            elif kind == "weekly_scoped":
                scope = item.get("scope") if isinstance(item.get("scope"), dict) else {}
                model = (
                    scope.get("model") if isinstance(scope.get("model"), dict) else {}
                )
                surface = (
                    scope.get("surface")
                    if isinstance(scope.get("surface"), dict)
                    else {}
                )
                scoped_name = (
                    model.get("display_name") or surface.get("display_name") or "scoped"
                )
                name = "Weekly " + str(scoped_name)
            else:
                name = kind
            entries.append(
                UsageEntry(
                    name=name,
                    percent_used=clamp_percent(item.get("percent")),
                    reset_at=_reset(item.get("resets_at") or item.get("reset_at")),
                )
            )
    else:
        for name, key in (("5h", "five_hour"), ("Weekly", "seven_day")):
            window = payload.get(key)
            if not isinstance(window, dict) or _num(window.get("utilization")) is None:
                continue
            entries.append(
                UsageEntry(
                    name=name,
                    percent_used=clamp_percent(window.get("utilization")),
                    reset_at=_reset(window.get("resets_at") or window.get("reset_at")),
                )
            )
    if not entries:
        return _failure(provider_id, "Could not parse Claude usage response")
    return _ok(provider_id, entries)


def _window_name(seconds: float | None, fallback: str) -> str:
    if seconds is not None and seconds >= 2_592_000:
        return "Monthly"
    if seconds is not None and seconds >= 604_800:
        return "Weekly"
    if seconds is not None and seconds >= 14_400:
        return "5h"
    return fallback


def _window_reset(window: dict, now: int) -> int:
    reset_at = _reset(
        window.get("reset_at") or window.get("resets_at") or window.get("resetAt")
    )
    if reset_at:
        return reset_at
    reset_after = _num(window.get("reset_after_seconds"))
    return now + int(reset_after) if reset_after is not None else 0


def parse_codex_usage(payload: Any, *, now: int | None = None) -> ProviderUsage:
    provider_id = "codex"
    if not isinstance(payload, dict):
        return _failure(provider_id, "Could not parse Codex usage.")
    current = int(datetime.now().timestamp()) if now is None else now
    rate_limit = (
        payload.get("rate_limit") if isinstance(payload.get("rate_limit"), dict) else {}
    )
    entries: list[UsageEntry] = []
    for key, fallback in (("primary_window", "5h"), ("secondary_window", "Weekly")):
        window = rate_limit.get(key)
        if not isinstance(window, dict):
            continue
        percent = _num(window.get("used_percent"))
        if percent is None:
            percent = _num(window.get("used_percentage"))
        if percent is None:
            continue
        window_seconds = _num(window.get("limit_window_seconds"))
        entries.append(
            UsageEntry(
                name=_window_name(window_seconds, fallback),
                percent_used=clamp_percent(percent),
                reset_at=_window_reset(window, current),
            )
        )
    code_review = payload.get("code_review_rate_limit")
    if isinstance(code_review, dict):
        window = code_review.get("primary_window")
        if isinstance(window, dict) and _num(window.get("used_percent")) is not None:
            entries.append(
                UsageEntry(
                    name="Code Review",
                    percent_used=clamp_percent(window.get("used_percent")),
                    reset_at=_window_reset(window, current),
                )
            )
    spend_control = (
        payload.get("spend_control")
        if isinstance(payload.get("spend_control"), dict)
        else {}
    )
    individual_limit = spend_control.get("individual_limit")
    if isinstance(individual_limit, dict):
        remaining = _num(individual_limit.get("remaining_percent"))
        if remaining is not None:
            reset_at = _reset(
                individual_limit.get("resets_at") or individual_limit.get("reset_at")
            )
            entries.append(
                UsageEntry("Credits", clamp_percent(100 - remaining), reset_at)
            )
    if not entries:
        return _failure(provider_id, "Could not read Codex usage.")
    credits = (
        payload.get("credits") if isinstance(payload.get("credits"), dict) else None
    )
    return _ok(
        provider_id,
        entries,
        plan=_name(payload.get("plan_type")) or None,
        extra={"credits": credits},
    )


def _copilot_reset(root: dict, snapshot: dict) -> int:
    value = (
        snapshot.get("quota_reset_at")
        or snapshot.get("reset_at")
        or snapshot.get("reset_date")
        or root.get("quota_reset_date_utc")
        or root.get("quota_reset_at")
        or root.get("quota_reset_date")
        or root.get("reset_at")
        or 0
    )
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        value += "T00:00:00Z"
    return _reset(value)


def _copilot_snapshot(root: dict, key: str, name: str) -> UsageEntry | None:
    snapshots = root.get("quota_snapshots") or root.get("quotaSnapshots") or {}
    if not isinstance(snapshots, dict):
        return None
    quota = snapshots.get(key)
    if (
        not isinstance(quota, dict)
        or quota.get("has_quota") is False
        or quota.get("unlimited") is True
    ):
        return None
    entitlement = _num(quota.get("entitlement")) or 0
    remaining_count = _num(quota.get("remaining"))
    percent_remaining = _num(quota.get("percent_remaining"))
    if entitlement > 0 and remaining_count is not None:
        remaining = remaining_count / entitlement * 100
    elif percent_remaining is not None:
        remaining = percent_remaining
    else:
        return None
    return UsageEntry(
        name=name,
        percent_used=clamp_percent(100 - remaining),
        reset_at=_copilot_reset(root, quota),
    )


def parse_copilot_usage(payload: Any) -> ProviderUsage:
    provider_id = "copilot"
    if not isinstance(payload, dict):
        return _failure(provider_id, "Could not parse GitHub Copilot usage.")
    sku = str(payload.get("access_type_sku") or "")
    if re.search(r"ended|expired|cancel", sku, re.IGNORECASE):
        return _failure(
            provider_id,
            "This GitHub account has no active Copilot plan.",
            status="unavailable",
            reason="no_subscription",
        )

    entries = [
        entry
        for key, name in (
            ("premium_interactions", "Premium Requests"),
            ("chat", "Chat"),
            ("completions", "Completions"),
        )
        if (entry := _copilot_snapshot(payload, key, name)) is not None
    ]
    if not entries:
        snapshots = payload.get("quota_snapshots") or payload.get("quotaSnapshots")
        return _failure(
            provider_id,
            "No GitHub Copilot usage data.",
            status="unavailable" if isinstance(snapshots, dict) else "error",
            reason="no_quota" if isinstance(snapshots, dict) else "",
        )
    return _ok(
        provider_id,
        entries,
        plan=_name(payload.get("copilot_plan") or payload.get("plan_type")) or None,
    )


def parse_opencode_usage(payload: Any) -> ProviderUsage:
    provider_id = "opencode"
    if not isinstance(payload, dict) or not isinstance(payload.get("usage"), dict):
        return _failure(provider_id, "Could not read OpenCode usage.")
    usage = payload["usage"]
    entries: list[UsageEntry] = []
    for key, name in (
        ("rolling", "Rolling"),
        ("weekly", "Weekly"),
        ("monthly", "Monthly"),
    ):
        window = usage.get(key)
        if not isinstance(window, dict):
            continue
        if str(window.get("status") or "ok") != "ok":
            continue
        percent = _num(window.get("percent"))
        if percent is None:
            continue
        entries.append(
            UsageEntry(
                name=name,
                percent_used=clamp_percent(percent),
                reset_at=_reset(window.get("resetsAt") or window.get("reset_at")),
            )
        )
    if not entries:
        return _failure(provider_id, "Could not read OpenCode usage.")
    return _ok(provider_id, entries)


def _zai_window_minutes(item: dict) -> int | None:
    unit = str(_num(item.get("unit")) or "").removesuffix(".0")
    units = {"1": 1440, "3": 60, "5": 1, "6": 10_080}
    scale = units.get(unit)
    number = _num(item.get("number")) or 0
    if scale is None or number <= 0:
        return None
    return int(scale * number)


def _zai_window_name(item: dict, minutes: int | None) -> str:
    if item.get("type") == "TIME_LIMIT":
        return "MCP"
    if minutes == 300 or (minutes is None and item.get("type") == "TOKENS_LIMIT"):
        return "5h"
    if minutes == 1440:
        return "Daily"
    if minutes == 10_080:
        return "Weekly"
    if minutes is None:
        return "Quota"
    if minutes % 1440 == 0:
        return f"{minutes // 1440}d"
    if minutes % 60 == 0:
        return f"{minutes // 60}h"
    return f"{minutes}m"


def _zai_percent(item: dict) -> float:
    limit = _num(item.get("usage"))
    current = _num(item.get("currentValue"))
    remaining = _num(item.get("remaining"))
    used = (
        current
        if current is not None
        else (
            limit - remaining if remaining is not None and limit is not None else None
        )
    )
    if limit is not None and limit > 0 and used is not None:
        return clamp_percent(round(used * 100 / limit, 2))
    return clamp_percent(item.get("percentage"))


def parse_zai_usage(payload: Any) -> ProviderUsage:
    provider_id = "zai"
    if not isinstance(payload, dict):
        return _failure(provider_id, "Could not parse Z.ai quota response.")
    if payload.get("success") is False or str(payload.get("code", 200)) != "200":
        code = str(payload.get("code", ""))
        message = _name(payload.get("msg") or payload.get("message") or "unknown error")
        if re.fullmatch(r"(401|100[0-9])", code):
            return _failure(
                provider_id,
                f"Z.ai rejected this API key: {message}.",
                reason="auth_expired",
            )
        if re.fullmatch(r"5[0-9][0-9]", code):
            return _failure(
                provider_id,
                f"Z.ai reported a server error: {message}.",
                reason="http_error",
            )
        return _failure(
            provider_id, f"Z.ai rejected the request: {message}.", reason="api_error"
        )
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    limits = data.get("limits")
    if not isinstance(limits, list):
        return _failure(provider_id, "Could not parse Z.ai quota response.")
    scored: list[tuple[int, UsageEntry]] = []
    for item in limits:
        if not isinstance(item, dict) or item.get("type") not in (
            "TOKENS_LIMIT",
            "CREDIT_LIMIT",
            "TIME_LIMIT",
        ):
            continue
        minutes = _zai_window_minutes(item)
        order = 1_000_000 if item.get("type") == "TIME_LIMIT" else (minutes or 300)
        scored.append(
            (
                order,
                UsageEntry(
                    name=_zai_window_name(item, minutes),
                    percent_used=_zai_percent(item),
                    reset_at=_reset(
                        item.get("nextResetTime") or item.get("next_reset_time")
                    ),
                ),
            )
        )
    if not scored:
        return _failure(
            provider_id,
            "Z.ai reported no Coding Plan quota for this key.",
            status="unavailable",
            reason="no_quota",
        )
    entries = [entry for _, entry in sorted(scored, key=lambda pair: pair[0])]
    return _ok(
        provider_id,
        entries,
        plan=_name(data.get("level") or data.get("planName")) or None,
    )


def _ratio_entry(name: str, window: Any) -> UsageEntry | None:
    if not isinstance(window, dict):
        return None
    ratio = _num(window.get("used_ratio"))
    if ratio is None:
        return None
    return UsageEntry(
        name=name,
        percent_used=clamp_percent(round(ratio * 100, 2)),
        reset_at=_reset(
            window.get("reset_time") or window.get("resetTime") or window.get("resetAt")
        ),
    )


def _count_entry(name: str, detail: Any) -> UsageEntry | None:
    if not isinstance(detail, dict):
        return None
    limit = _num(detail.get("limit"))
    counted = _num(detail.get("used"))
    remaining = _num(detail.get("remaining"))
    used = (
        counted
        if counted is not None
        else (
            limit - remaining if remaining is not None and limit is not None else None
        )
    )
    if limit is None or limit <= 0 or used is None:
        return None
    return UsageEntry(
        name=name,
        percent_used=clamp_percent(round(used * 100 / limit, 2)),
        reset_at=_reset(
            detail.get("resetTime") or detail.get("reset_time") or detail.get("resetAt")
        ),
    )


def _kimi_window_name(item: dict) -> str:
    window = item.get("window") if isinstance(item.get("window"), dict) else {}
    duration = _num(window.get("duration")) or 0
    unit = (
        str(window.get("timeUnit") or "")
        .upper()
        .removeprefix("TIME_UNIT_")
        .removesuffix("S")
    )
    scale = {"MINUTE": 1, "HOUR": 60, "DAY": 1440, "WEEK": 10_080, "MONTH": 43_200}.get(
        unit
    )
    if scale is None or duration <= 0:
        return "Limit"
    minutes = duration * scale
    if minutes == 300:
        return "5h"
    if minutes == 1440:
        return "Daily"
    if minutes == 10_080:
        return "Weekly"
    if 40_320 <= minutes <= 44_640:
        return "Monthly"
    if minutes % 60 == 0:
        return f"{int(minutes // 60)}h"
    return f"{int(minutes)}m"


def parse_kimi_usage(payload: Any) -> ProviderUsage:
    provider_id = "kimi"
    if not isinstance(payload, dict):
        return _failure(provider_id, "Could not parse Kimi Code usage response.")
    entries: list[UsageEntry] = []
    usages = payload.get("usages")
    if isinstance(usages, dict):
        for name, key in (
            ("5h", "limit_5h"),
            ("Weekly", "limit_7d"),
            ("Monthly", "limit_month_total"),
            ("Monthly Code", "limit_month_code"),
        ):
            if entry := _ratio_entry(name, usages.get(key)):
                entries.append(entry)
    else:
        has_legacy = isinstance(payload.get("limits"), list) or isinstance(
            payload.get("usage"), dict
        )
        if not has_legacy:
            return _failure(provider_id, "Could not parse Kimi Code usage response.")
        limits = (
            payload.get("limits") if isinstance(payload.get("limits"), list) else []
        )
        entries.extend(
            entry
            for item in limits
            if isinstance(item, dict)
            if (entry := _count_entry(_kimi_window_name(item), item.get("detail")))
        )
        if entry := _count_entry("Weekly", payload.get("usage")):
            entries.append(entry)
    if not entries:
        return _failure(
            provider_id,
            "Kimi Code reported no usage windows for this account.",
            status="unavailable",
            reason="no_quota",
        )
    user = payload.get("user") if isinstance(payload.get("user"), dict) else {}
    membership = (
        user.get("membership") if isinstance(user.get("membership"), dict) else {}
    )
    raw_plan = membership.get("level")
    plan = None
    if isinstance(raw_plan, str):
        plan = raw_plan.removeprefix("LEVEL_").lower().replace("_", " ")
    return _ok(provider_id, entries, plan=plan)


def parse_deepseek_usage(payload: Any) -> ProviderUsage:
    provider_id = "deepseek"
    if not isinstance(payload, dict) or not isinstance(
        payload.get("balance_infos"), list
    ):
        return _failure(provider_id, "Could not parse DeepSeek balance response.")
    balances: list[Balance] = []
    for item in payload["balance_infos"]:
        if not isinstance(item, dict):
            continue
        balances.append(
            Balance(
                currency=_name(item.get("currency")) or "USD",
                total=_num(item.get("total_balance")) or 0,
                granted=_num(item.get("granted_balance")) or 0,
                topped_up=_num(item.get("topped_up_balance")) or 0,
            )
        )
    return _ok(
        provider_id,
        balances=balances,
        extra={"is_available": payload.get("is_available")},
    )


def parse_openrouter_usage(payload: Any) -> ProviderUsage:
    provider_id = "openrouter"
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
        return _failure(provider_id, "Could not parse OpenRouter credits response.")
    data = payload["data"]
    purchased = _num(data.get("total_credits"))
    used = _num(data.get("total_usage"))
    if purchased is None or used is None:
        return _failure(provider_id, "Could not parse OpenRouter credits response.")
    return _ok(
        provider_id,
        balances=[
            Balance(
                currency="USD",
                total=purchased - used,
                purchased=purchased,
                used=used,
            )
        ],
    )


def _budget_entry(name: str, budget: Any, sub_payg: bool = False) -> UsageEntry | None:
    if not isinstance(budget, dict):
        return None
    initial = _num(budget.get("initial_budget")) or 0
    percentage = _num(budget.get("usage_percentage"))
    if initial <= 0 or percentage is None:
        return None
    details = []
    if initial > 0:
        details.append("Budget: " + format_money(initial, budget.get("currency")))
    payg = (
        budget.get("payg_enabled")
        if budget.get("payg_enabled") is not None
        else sub_payg
    )
    if payg is True:
        details.append("Pay-as-you-go enabled")
    return UsageEntry(
        name=name,
        percent_used=clamp_percent(round(percentage, 2)),
        reset_at=_reset(budget.get("reset_at") or budget.get("resetAt")),
        details=details,
    )


def _mistral_plan(subscription: Any) -> str | None:
    if not isinstance(subscription, dict):
        return None
    if subscription.get("enterprise") is True:
        return "Enterprise"
    raw = subscription.get("plan_name")
    plan = raw.upper() if isinstance(raw, str) else ""
    return {"FREE": "Free", "INDIVIDUAL": "Pro", "EDU": "Student", "TEAM": "Team"}.get(
        plan, raw if raw else None
    )


def parse_mistral_usage(payload: Any, *, subscription: Any = None) -> ProviderUsage:
    provider_id = "mistral"
    if not isinstance(payload, dict) or not (
        {"api_budget", "vibe_budget"} & payload.keys()
    ):
        return _failure(provider_id, "Could not parse Mistral budget response.")
    sub = subscription if isinstance(subscription, dict) else {}
    sub_payg = bool(sub.get("payg_enabled"))
    vibe_payg = bool(sub.get("vibe_payg_enabled"))
    entries = []
    if entry := _budget_entry("API", payload.get("api_budget"), sub_payg):
        entries.append(entry)
    if entry := _budget_entry("Vibe", payload.get("vibe_budget"), vibe_payg):
        entries.append(entry)
    if not entries:
        return _failure(
            provider_id,
            "Mistral reported no monthly budget for this account.",
            status="unavailable",
            reason="no_quota",
        )
    return _ok(provider_id, entries, plan=_mistral_plan(subscription))


def _amount(value: Any) -> float:
    if isinstance(value, dict):
        return _num(value.get("val")) or 0
    return _num(value) or 0


def parse_grok_usage(payload: Any) -> ProviderUsage:
    provider_id = "grok"
    if not isinstance(payload, dict) or not isinstance(payload.get("config"), dict):
        return _failure(provider_id, "Could not parse Grok usage response.")
    config = payload["config"]
    current_period = (
        config.get("currentPeriod")
        if isinstance(config.get("currentPeriod"), dict)
        else {}
    )
    reset_at = _reset(
        current_period.get("end")
        or config.get("billingPeriodEnd")
        or config.get("currentPeriodEnd")
    )
    kind = ""
    if _num(config.get("creditUsagePercent")) is not None:
        percent = clamp_percent(config.get("creditUsagePercent"))
        kind = "plan"
    elif _amount(config.get("onDemandCap")) > 0:
        percent = clamp_percent(
            100
            * _amount(config.get("onDemandUsed"))
            / _amount(config.get("onDemandCap"))
        )
        kind = "on_demand"
    elif current_period or config.get("billingPeriodEnd"):
        percent = 0
        kind = "plan"
    else:
        return _failure(
            provider_id, "No Grok usage data.", status="unavailable", reason="no_quota"
        )
    return _ok(
        provider_id,
        [
            UsageEntry(
                name="Billing", percent_used=percent, reset_at=reset_at, kind=kind
            )
        ],
        plan="SuperGrok" if config.get("isUnifiedBillingUser") is True else "Grok",
    )


def _clamp_pct01(value: float) -> float:
    return min(1, max(0, value))


def _antigravity_bucket(item: dict) -> tuple[list[int | str], UsageEntry] | None:
    bucket_id = item.get("bucketId")
    remaining_fraction = _num(item.get("remainingFraction"))
    if not isinstance(bucket_id, str) or remaining_fraction is None:
        return None
    match = re.search(r"-(5h|weekly)$", bucket_id)
    window = item.get("window") or (match.group(1) if match else "")
    stripped = re.sub(r"-(5h|weekly)$", "", bucket_id)
    if bucket_id.startswith("gemini-argon-"):
        family = "Gemini Argon"
    elif bucket_id.startswith("gemini-carbon-"):
        family = "Gemini Carbon"
    elif bucket_id.startswith("gemini-"):
        family = "Gemini"
    elif bucket_id.startswith("3p-"):
        family = "Claude & GPT"
    else:
        family = re.sub(r"[-_]", " ", stripped)
    family_rank = {
        "Gemini": 0,
        "Gemini Argon": 1,
        "Gemini Carbon": 2,
        "Claude & GPT": 3,
    }.get(family, 4)
    window_rank = 0 if window == "5h" else (1 if window == "weekly" else 2)
    window_label = (
        "5 hour limit"
        if window == "5h"
        else ("Weekly limit" if window == "weekly" else "Limit")
    )
    reset_at = _reset(
        item.get("resetAt") or item.get("reset_at") or item.get("resetTime")
    )
    entry = UsageEntry(
        name=f"{family} - {window_label}",
        percent_used=round((1 - _clamp_pct01(remaining_fraction)) * 100),
        reset_at=reset_at,
    )
    return [family_rank, window_rank, bucket_id], entry


def parse_antigravity_usage(payload: Any) -> ProviderUsage:
    provider_id = "antigravity"
    if not isinstance(payload, dict):
        return _failure(provider_id, "Could not read Antigravity usage.")
    if isinstance(payload.get("buckets"), list):
        raw_buckets = payload["buckets"]
    elif isinstance(payload.get("groups"), list):
        raw_buckets = [
            bucket
            for group in payload["groups"]
            if isinstance(group, dict) and isinstance(group.get("buckets"), list)
            for bucket in group["buckets"]
        ]
    elif isinstance(payload.get("entries"), list):
        raw_buckets = payload["entries"]
    else:
        return _failure(provider_id, "Could not read Antigravity usage.")
    scored: list[tuple[list[int | str], UsageEntry]] = []
    seen: set[str] = set()
    for item in raw_buckets:
        if not isinstance(item, dict) or item.get("disabled") is True:
            continue
        bucket_id = item.get("bucketId", "")
        if bucket_id in seen:
            continue
        if converted := _antigravity_bucket(item):
            seen.add(str(bucket_id))
            scored.append(converted)
    if not scored:
        return _failure(
            provider_id, "Antigravity did not return usable quota information."
        )
    scored.sort(key=lambda pair: pair[0])
    return _ok(provider_id, [entry for _, entry in scored])


# ── Service ──────────────────────────────────────────────────────────────────


def clamp_refresh_interval(value: Any) -> int:
    try:
        seconds = int(float(value))
    except (ValueError, TypeError, OverflowError):
        seconds = 60
    return min(300, max(30, seconds))


def expire_passed_windows(provider: ProviderUsage, now: int) -> ProviderUsage:
    """Return provider data with elapsed reset windows shown as unused."""
    entries = [
        UsageEntry(
            name=entry.name,
            percent_used=0,
            reset_at=0,
            kind=entry.kind,
            details=list(entry.details),
        )
        if entry.reset_at > 0 and entry.reset_at <= now
        else replace(entry, details=list(entry.details))
        for entry in provider.entries
    ]
    return replace(provider, entries=entries)


class AIUsageService(SingletonService):
    """Concurrent, per-provider AI quota service."""

    @Signal
    def updated(self) -> None:
        """Emitted when provider data changes."""

    def __init__(self):
        super().__init__()
        self.data: dict[str, ProviderUsage] = {}
        self._last_good: dict[str, ProviderUsage] = {}
        self._refresh_in_flight = False
        self._refresh_requested = False
        self._pending_providers: list[str] | None = None
        self._active_providers = list(PROVIDERS)
        self._lock = threading.RLock()
        self._timer_id: int | None = None
        self._stopped = True

    @staticmethod
    def _select_providers(providers: list[str] | tuple[str, ...] | None) -> list[str]:
        if providers is None:
            return list(PROVIDERS)
        requested = set(providers)
        return [provider_id for provider_id in PROVIDERS if provider_id in requested]

    def _fetch_one(self, provider_id: str) -> tuple[str, ProviderUsage]:
        try:
            fetcher = PROVIDER_FETCHERS[provider_id]
            result = fetcher()
            if not isinstance(result, ProviderUsage):
                raise TypeError("provider returned invalid result")
            result.id = provider_id
            result.label = PROVIDER_LABELS[provider_id]
            if not result.captured_at:
                result.captured_at = int(time.time())
            return provider_id, result
        except Exception:  # provider boundary: never poison sibling providers
            return provider_id, _failure(
                provider_id, f"Could not read {PROVIDER_LABELS[provider_id]} usage."
            )

    def _fetch_all(self, provider_ids: list[str]) -> dict[str, ProviderUsage]:
        provider_ids = [
            provider_id for provider_id in provider_ids if provider_id in PROVIDERS
        ]
        if not provider_ids:
            return {}
        results: dict[str, ProviderUsage] = {}
        # Small provider count; no persistent pool or shutdown lifecycle needed.
        threads: list[threading.Thread] = []
        lock = threading.Lock()

        def run(provider_id: str) -> None:
            key, result = self._fetch_one(provider_id)
            with lock:
                results[key] = result

        for provider_id in provider_ids:
            thread = threading.Thread(target=run, args=(provider_id,), daemon=True)
            thread.start()
            threads.append(thread)
        for thread in threads:
            thread.join()
        return results

    def _apply_result(
        self, provider_id: str, result: ProviderUsage, now: int
    ) -> ProviderUsage:
        result = expire_passed_windows(result, now)
        if result.status == "ok":
            self._last_good[provider_id] = replace(
                result,
                stale=False,
                entries=[replace(entry) for entry in result.entries],
            )
            return result
        transient = result.reason in ("", "network", "rate_limited", "http_error")
        if result.status == "error" and transient:
            previous = self._last_good.get(provider_id)
            if previous and now - previous.captured_at < 86_400:
                return expire_passed_windows(replace(previous, stale=True), now)
        return result

    def _publish(self, results: dict[str, ProviderUsage]) -> bool:
        now = int(time.time())
        with self._lock:
            for provider_id, result in results.items():
                self.data[provider_id] = self._apply_result(provider_id, result, now)
            requested = self._refresh_requested
            pending_providers = self._pending_providers
            self._refresh_requested = False
            self._pending_providers = None
            self._refresh_in_flight = False
            stopped = self._stopped
        if not stopped:
            self.emit("updated")
        if requested and not stopped:
            self.refresh(pending_providers)
        return False

    def _worker(self, provider_ids: list[str]) -> None:
        results = self._fetch_all(provider_ids)
        GLib.idle_add(self._publish, results)

    def _refresh_sync(self, provider_ids: list[str]) -> None:
        """Synchronous test hook; production refresh is always off-thread."""
        self._refresh_in_flight = True
        results = self._fetch_all(
            [provider_id for provider_id in provider_ids if provider_id in PROVIDERS]
        )
        self._publish(results)

    def refresh(
        self, providers: list[str] | tuple[str, ...] | None = None
    ) -> threading.Thread | None:
        provider_ids = self._select_providers(
            list(providers) if providers is not None else None
        )
        with self._lock:
            if self._refresh_in_flight:
                self._refresh_requested = True
                self._pending_providers = provider_ids
                return None
            if not provider_ids:
                return None
            self._refresh_in_flight = True
        thread = threading.Thread(
            target=self._worker, args=(provider_ids,), daemon=True
        )
        thread.start()
        return thread

    def _tick(self) -> bool:
        if self._stopped:
            return False
        self.refresh(self._active_providers)
        return True

    def start(
        self,
        refresh_interval: Any = 60,
        providers: list[str] | tuple[str, ...] | None = None,
    ) -> None:
        interval = clamp_refresh_interval(refresh_interval)
        self._active_providers = self._select_providers(
            list(providers) if providers is not None else None
        )
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None
        self._stopped = False
        if self._active_providers:
            self._timer_id = GLib.timeout_add_seconds(interval, self._tick)
        self._tick()

    def stop(self) -> None:
        self._stopped = True
        self._refresh_requested = False
        self._pending_providers = None
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None


# ── Provider fetchers ────────────────────────────────────────────────────────


def _read_json(path: Path | str) -> Any:
    try:
        with open(Path(path).expanduser(), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError, TypeError):
        return None


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _exec_shell_stdout(command: str) -> str:
    try:
        proc = process.spawn(
            ["sh", "-c", command], process.STDOUT_PIPE | process.STDERR_PIPE
        )
        stdout, _stderr = process.communicate(proc)
    except (OSError, ValueError, TypeError, GLib.Error, process.ProcessTimeoutError):
        return ""
    if process.returncode(proc) != 0:
        return ""
    return stdout.decode("utf-8", errors="replace") if stdout else ""


def _secret_tool(*args: str) -> str:
    if not shutil.which("secret-tool"):
        return ""
    try:
        output = _exec_shell_stdout(shlex.join(["secret-tool", *args]))
    except (OSError, ValueError, TypeError):
        return ""
    return output.strip()


def _vault_key(provider: str) -> str:
    variable = "AIQ_VAULT_" + provider.upper().replace("-", "_")
    specification = _env(variable)
    if not specification:
        return ""
    try:
        words = shlex.split(specification)
    except ValueError:
        return ""
    return _secret_tool("lookup", *words) if words else ""


def request_json(
    url: str,
    headers: dict[str, str] | None = None,
    *,
    method: str = "GET",
    json_body: Any = None,
    form: dict[str, str] | None = None,
    timeout: float = 15,
) -> tuple[int, Any]:
    """Return HTTP status and decoded JSON without ever rendering credentials."""
    try:
        response = get_http_client().request(
            method,
            url,
            headers=headers or {},
            json=json_body,
            data=form,
            timeout=timeout,
        )
    except httpx.HTTPError:
        return 0, None
    try:
        body = response.json()
    except ValueError:
        body = None
    return response.status_code, body


def _http_failure(provider_id: str, code: int, service: str) -> ProviderUsage:
    if code == 429:
        reason, message = (
            "rate_limited",
            f"Too many requests to {service}. Try again shortly.",
        )
    elif code in (0, None):
        reason, message = (
            "network",
            f"Could not reach {service}. Check your connection and try again.",
        )
    else:
        reason, message = (
            "http_error",
            f"The request to {service} failed with HTTP {code}. Try again shortly.",
        )
    return _failure(provider_id, message, reason=reason)


def _unavailable(
    provider_id: str, message: str, reason: str = "not_authenticated"
) -> ProviderUsage:
    return _failure(provider_id, message, status="unavailable", reason=reason)


def _auth_failed(
    provider_id: str, message: str, code: int, service: str
) -> ProviderUsage:
    if code == 401:
        return _failure(provider_id, message, reason="auth_expired")
    if code == 403:
        return _failure(
            provider_id,
            f"{service} denied access for this account.",
            reason="access_denied",
        )
    return _http_failure(provider_id, code, service)


def _mapped_usage_result(
    provider_id: str,
    code: int,
    body: Any,
    parser,
    *,
    service: str,
    auth_expired: str,
    access_denied: str | None = None,
    unavailable_codes: tuple[int, ...] = (),
    unavailable_message: str | None = None,
) -> ProviderUsage:
    if 200 <= code < 300:
        return parser(body)
    if code == 401:
        return _failure(provider_id, auth_expired, reason="auth_expired")
    if code in unavailable_codes and unavailable_message:
        return _unavailable(provider_id, unavailable_message, reason="no_access")
    if code == 403 and access_denied:
        return _failure(provider_id, access_denied, reason="access_denied")
    return _http_failure(provider_id, code, service)


def _env_or_vault(*env_names: str, vault: str = "") -> str:
    """Return the first configured env value, then a vault lookup."""
    for env_name in env_names:
        value = _env(env_name)
        if value:
            return value
    return _vault_key(vault) if vault else ""


def _fetch_bearer_usage(
    provider_id: str,
    *,
    key: str,
    missing: str,
    url: str,
    parser,
    service: str,
    auth_expired: str = "",
    access_denied: str | None = None,
    unavailable_codes: tuple[int, ...] = (),
    unavailable_message: str | None = None,
    headers: dict[str, str] | None = None,
    auth_failed_message: str | None = None,
) -> ProviderUsage:
    """GET JSON with bearer auth and map it to ProviderUsage."""
    if not key:
        return _unavailable(provider_id, missing)
    request_headers = {"Authorization": f"Bearer {key}"}
    if headers:
        request_headers.update(headers)
    code, body = request_json(url, request_headers)
    if auth_failed_message is not None:
        if 200 <= code < 300:
            return parser(body)
        return _auth_failed(provider_id, auth_failed_message, code, service)
    return _mapped_usage_result(
        provider_id,
        code,
        body,
        parser,
        service=service,
        auth_expired=auth_expired,
        access_denied=access_denied,
        unavailable_codes=unavailable_codes,
        unavailable_message=unavailable_message,
    )


def _claude_cache(global_config: Path) -> ProviderUsage | None:
    payload = _read_json(global_config)
    if not isinstance(payload, dict) or not isinstance(
        payload.get("cachedUsageUtilization"), dict
    ):
        return None
    cache = payload["cachedUsageUtilization"]
    utilization = cache.get("utilization")
    if not isinstance(utilization, dict):
        return None
    parsed = parse_claude_usage(utilization)
    if parsed.status != "ok":
        return None
    parsed.captured_at = int(
        (_num(cache.get("fetchedAtMs")) or parsed.captured_at * 1000) / 1000
    )
    return parsed


def fetch_claude() -> ProviderUsage:
    provider_id = "claude"
    configured_home = _env("CLAUDE_CONFIG_DIR")
    config_dir = Path(configured_home or Path(HOME_DIR) / ".claude").expanduser()
    global_config = (
        Path(configured_home) / ".claude.json"
        if configured_home
        else Path(HOME_DIR) / ".claude.json"
    )
    cached = _claude_cache(global_config.expanduser())
    credentials = _read_json(config_dir / ".credentials.json")
    oauth = (
        credentials.get("claudeAiOauth", {}) if isinstance(credentials, dict) else {}
    )
    access_token = oauth.get("accessToken", "") if isinstance(oauth, dict) else ""
    if not isinstance(access_token, str) or not access_token:
        if cached:
            return cached
        return _unavailable(
            provider_id,
            "Claude is not logged in. Run claude in a terminal and sign in.",
        )
    headers = {
        "Authorization": f"Bearer {access_token}",
        "anthropic-beta": "oauth-2025-04-20",
        "User-Agent": "tsumiki-ai-usage",
    }
    code, body = request_json("https://api.anthropic.com/api/oauth/usage", headers)
    if 200 <= code < 300:
        parsed = parse_claude_usage(body)
        if parsed.status == "ok":
            return parsed
        if cached:
            cached.stale = True
            return cached
        return parsed
    if cached and (code in (0, 429) or code >= 500):
        cached.stale = True
        return cached
    if code == 401:
        return _failure(
            provider_id,
            "Claude login expired. Start Claude Code to refresh it.",
            reason="auth_expired",
        )
    if code == 403:
        return _failure(
            provider_id,
            "Claude usage access was denied for this account.",
            reason="access_denied",
        )
    return _http_failure(provider_id, code, "the Claude usage service")


def _codex_api_home() -> Path:
    return Path(_env("CODEX_HOME") or Path(HOME_DIR) / ".codex").expanduser()


def fetch_codex() -> ProviderUsage:
    provider_id = "codex"
    auth = _read_json(_codex_api_home() / "auth.json")
    tokens = auth.get("tokens", {}) if isinstance(auth, dict) else {}
    if not isinstance(tokens, dict):
        tokens = {}
    access_token = tokens.get("access_token", "")
    headers = {"User-Agent": "codex-cli"}
    account_id = tokens.get("account_id")
    if isinstance(account_id, str) and account_id:
        headers["ChatGPT-Account-Id"] = account_id
    return _fetch_bearer_usage(
        provider_id,
        key=access_token if isinstance(access_token, str) else "",
        missing="Codex is not logged in. Run codex login in a terminal.",
        url="https://chatgpt.com/backend-api/wham/usage",
        parser=parse_codex_usage,
        service="the Codex usage service",
        auth_expired="Codex login expired. Run codex login again.",
        access_denied="Codex usage access was denied for this account.",
        headers=headers,
    )


def _copilot_token() -> str:
    token = _env("COPILOT_GITHUB_TOKEN")
    if token:
        return token
    if not shutil.which("gh"):
        return ""
    output = _exec_shell_stdout("gh auth token")
    return output.strip()


def fetch_copilot() -> ProviderUsage:
    provider_id = "copilot"
    access_token = _copilot_token()
    if not access_token:
        return _unavailable(
            provider_id,
            (
                "GitHub Copilot is not connected. "
                "Sign in with gh auth login, or set COPILOT_GITHUB_TOKEN."
            ),
        )
    headers = {
        "Authorization": f"token {access_token}",
        "Editor-Version": "vscode/1.96.2",
        "Editor-Plugin-Version": "copilot-chat/0.26.7",
        "User-Agent": "GitHubCopilotChat/0.26.7",
        "X-GitHub-Api-Version": "2025-04-01",
    }
    code, body = request_json("https://api.github.com/copilot_internal/user", headers)
    return _mapped_usage_result(
        provider_id,
        code,
        body,
        parse_copilot_usage,
        service="the GitHub Copilot usage service",
        auth_expired="GitHub Copilot login expired. Run gh auth login again.",
        unavailable_codes=(403, 404),
        unavailable_message="This GitHub login has no Copilot usage data.",
    )


def _opencode_db_key(data_dir: Path) -> str:
    database = data_dir / "opencode.db"
    if not database.is_file():
        return ""
    try:
        connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=2)
        connection.execute("PRAGMA query_only = ON")
        try:
            query = """
                SELECT json_extract(value, '$.key')
                FROM credential
                WHERE integration_id = 'opencode-go'
                  AND json_extract(value, '$.key') <> ''
                ORDER BY coalesce(active, 0) DESC, time_updated DESC
                LIMIT 1
            """
            row = connection.execute(query).fetchone()
        except sqlite3.Error:
            row = connection.execute(
                "SELECT json_extract(value, '$.key') FROM credential "
                "WHERE integration_id = 'opencode-go' LIMIT 1"
            ).fetchone()
        connection.close()
    except sqlite3.Error:
        return ""
    return str(row[0] or "").strip() if row else ""


def fetch_opencode() -> ProviderUsage:
    provider_id = "opencode"
    key = _env("OPENCODE_GO_API_KEY") or _env("OPENCODE_API_KEY")
    data_dir = Path(
        _env("OPENCODE_DATA_DIR") or Path(HOME_DIR) / ".local/share/opencode"
    ).expanduser()
    if os.environ.get("XDG_DATA_HOME") and not _env("OPENCODE_DATA_DIR"):
        data_dir = Path(os.environ["XDG_DATA_HOME"]) / "opencode"
    if not key:
        key = _opencode_db_key(data_dir)
    if not key:
        auth = _read_json(data_dir / "auth.json")
        if isinstance(auth, dict):
            entry = auth.get("opencode-go")
            if isinstance(entry, dict) and isinstance(entry.get("key"), str):
                key = entry["key"].strip()
    if not key:
        key = _vault_key("opencode")
    return _fetch_bearer_usage(
        provider_id,
        key=key,
        missing=(
            "OpenCode Go is not connected. Run opencode /connect or set an API key."
        ),
        url="https://opencode.ai/zen/go/v1/usage",
        parser=parse_opencode_usage,
        service="the OpenCode Go usage service",
        auth_expired="OpenCode Go rejected the API key. Run opencode /connect again.",
        access_denied="OpenCode Go usage access was denied for this key.",
    )


def fetch_zai() -> ProviderUsage:
    provider_id = "zai"
    key = _env("ZAI_API_KEY") or _vault_key("zai")
    if not key:
        return _unavailable(
            provider_id, "Set your Z.ai Coding Plan API key in ZAI_API_KEY."
        )
    host = _env("ZAI_API_HOST")
    if not host:
        region = _env("ZAI_REGION").lower()
        host = (
            "open.bigmodel.cn"
            if region in ("china", "cn", "open.bigmodel.cn")
            else "api.z.ai"
        )
    host = host.removeprefix("https://").removeprefix("http://").rstrip("/")
    if host not in ("api.z.ai", "open.bigmodel.cn"):
        return _failure(
            provider_id,
            "Unknown Z.ai API host. Use api.z.ai or open.bigmodel.cn.",
            reason="invalid_config",
        )
    headers = {"Authorization": f"Bearer {key}", "Accept-Language": "en-US,en"}
    code, body = request_json(f"https://{host}/api/monitor/usage/quota/limit", headers)
    if 200 <= code < 300:
        return parse_zai_usage(body)
    if code in (401, 403):
        return _failure(
            provider_id,
            "Z.ai rejected this API key. Check ZAI_API_KEY.",
            reason="auth_expired",
        )
    return _http_failure(provider_id, code, "the Z.ai quota service")


def _kimi_credentials() -> tuple[Path | None, dict]:
    homes = [
        _env("KIMI_CODE_HOME"),
        str(Path(HOME_DIR) / ".kimi-code"),
        str(Path(HOME_DIR) / ".kimi"),
    ]
    for home in homes:
        if not home:
            continue
        path = Path(home).expanduser() / "credentials" / "kimi-code.json"
        payload = _read_json(path)
        if isinstance(payload, dict):
            return path, payload
    return None, {}


def fetch_kimi() -> ProviderUsage:
    provider_id = "kimi"
    key = _env("KIMI_API_KEY") or _vault_key("kimi")
    rejected = "Kimi rejected this API key. Check KIMI_API_KEY."
    if not key:
        _, credentials = _kimi_credentials()
        token = credentials.get("access_token")
        if isinstance(token, str) and token:
            expires_at = _num(credentials.get("expires_at")) or 0
            if expires_at <= int(time.time()) + 60:
                return _failure(
                    provider_id,
                    (
                        "The kimi login token expired. "
                        "Run kimi to refresh it, or set KIMI_API_KEY."
                    ),
                    reason="auth_expired",
                )
            key = token
            rejected = "Kimi rejected the kimi login token. Run kimi to sign in again."
    if not key:
        return _unavailable(
            provider_id,
            "Kimi Code is not connected. Sign in with kimi, or set KIMI_API_KEY.",
        )
    base = (_env("KIMI_CODE_BASE_URL") or "https://api.kimi.com/coding/v1").rstrip("/")
    if not (
        base.startswith("https://api.kimi.com/")
        or base.startswith("https://api.kimi.ai/")
    ):
        return _failure(
            provider_id,
            "Unknown Kimi Code address. Use an official Kimi Code URL.",
            reason="invalid_config",
        )
    headers = {"Authorization": f"Bearer {key}", "User-Agent": "dms-ai-quotas"}
    code, body = request_json(f"{base}/usages", headers)
    if 200 <= code < 300:
        return parse_kimi_usage(body)
    if code in (401, 403):
        return _failure(provider_id, rejected, reason="auth_expired")
    if code == 404:
        return _failure(
            provider_id,
            "Kimi Code usage is not available for this account.",
            reason="access_denied",
        )
    return _http_failure(provider_id, code, "the Kimi Code usage service")


def fetch_deepseek() -> ProviderUsage:
    return _fetch_bearer_usage(
        "deepseek",
        key=_env_or_vault("DEEPSEEK_API_KEY", vault="deepseek"),
        missing="Set DEEPSEEK_API_KEY for DeepSeek balance access.",
        url="https://api.deepseek.com/user/balance",
        parser=parse_deepseek_usage,
        service="the DeepSeek API",
        auth_failed_message="DeepSeek rejected this API key. Check DEEPSEEK_API_KEY.",
    )


def fetch_openrouter() -> ProviderUsage:
    return _fetch_bearer_usage(
        "openrouter",
        key=_env_or_vault("OPENROUTER_API_KEY", vault="openrouter"),
        missing="Set OPENROUTER_API_KEY for OpenRouter credit access.",
        url="https://openrouter.ai/api/v1/credits",
        parser=parse_openrouter_usage,
        service="the OpenRouter API",
        auth_failed_message=(
            "OpenRouter rejected this API key. Check OPENROUTER_API_KEY."
        ),
    )


def _mistral_env_key(vibe_home: Path) -> str:
    try:
        lines = (vibe_home / ".env").read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for line in lines:
        match = re.match(r"\s*(?:export\s+)?MISTRAL_API_KEY\s*=\s*(.*?)\s*$", line)
        if not match:
            continue
        value = match.group(1)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if value:
            return value
    return ""


def _mistral_vibe_keyring_key() -> str:
    for service in ("ai.mistral.vibe", "vibe"):
        value = _secret_tool(
            "lookup", "service", service, "username", "MISTRAL_API_KEY"
        )
        if value and value != "vibe-cli-oidc":
            return value
    return ""


def fetch_mistral() -> ProviderUsage:
    provider_id = "mistral"
    key = _env("MISTRAL_API_KEY")
    if key == "vibe-cli-oidc":
        key = ""
    key = key or _vault_key("mistral")
    vibe_home = Path(_env("VIBE_HOME") or Path(HOME_DIR) / ".vibe").expanduser()
    if not key and vibe_home.is_dir():
        key = _mistral_env_key(vibe_home)
        if key == "vibe-cli-oidc":
            key = ""
        key = key or _mistral_vibe_keyring_key()
    if not key:
        return _unavailable(
            provider_id,
            (
                "Set MISTRAL_API_KEY, sign in with Mistral Vibe, "
                "or configure a keyring entry."
            ),
        )
    headers = {"Authorization": f"Bearer {key}"}
    code, body = request_json("https://api.mistral.ai/v1/billing/budget", headers)
    if 200 <= code < 300:
        sub_code, subscription = request_json(
            "https://api.mistral.ai/v1/billing/subscription", headers
        )
        subscription = (
            subscription if sub_code == 200 and isinstance(subscription, dict) else None
        )
        return parse_mistral_usage(body, subscription=subscription)
    if code == 401:
        return _failure(
            provider_id,
            "Mistral rejected this API key. Check MISTRAL_API_KEY.",
            reason="auth_expired",
        )
    if code == 403:
        return _failure(
            provider_id,
            "Mistral denied billing budget access for this key.",
            reason="access_denied",
        )
    return _http_failure(provider_id, code, "the Mistral API")


def fetch_grok() -> ProviderUsage:
    provider_id = "grok"
    auth = _read_json(
        Path(_env("GROK_HOME") or Path(HOME_DIR) / ".grok").expanduser() / "auth.json"
    )
    access_token = ""
    email = None
    if isinstance(auth, dict) and auth:
        first = next(iter(auth.values()))
        if isinstance(first, dict):
            access_token = first.get("key") or ""
            email = first.get("email") or None
    if not isinstance(access_token, str) or not access_token:
        return _unavailable(
            provider_id, "Grok is not logged in. Run grok login in a terminal."
        )
    headers = {
        "Authorization": f"Bearer {access_token}",
        "User-Agent": "dms-ai-quotas",
        "x-grok-client-mode": "cli",
    }
    code, body = request_json(
        "https://cli-chat-proxy.grok.com/v1/billing?format=credits", headers
    )
    if 200 <= code < 300:
        result = parse_grok_usage(body)
        result.extra["email"] = email
        return result
    if code in (401, 403):
        return _failure(
            provider_id,
            "Grok login expired. Run grok login again.",
            reason="auth_expired",
        )
    return _http_failure(provider_id, code, "the Grok usage service")


def _antigravity_arch() -> str:
    import platform

    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        return "x64"
    if machine in ("aarch64", "arm64"):
        return "arm64"
    return machine


ANTIGRAVITY_UA = (
    "antigravity/hub/2.24.0 (aidev_client; os_type=linux; "
    f"arch={_antigravity_arch()}; cl=963137146)"
)


def _antigravity_token() -> tuple[str, str] | None:
    keyring = _secret_tool("lookup", "service", "gemini", "username", "antigravity")
    if keyring:
        try:
            payload = json.loads(keyring)
            token = payload.get("token", {})
            access_token = token.get("access_token", "")
            expiry = token.get("expiry", "")
            expires_at = parse_timestamp(expiry)
            if access_token and expires_at > int(time.time()) + 60:
                return access_token, ""
        except (ValueError, TypeError, AttributeError):
            pass
    for token_file in (
        sorted(
            Path(Path(HOME_DIR) / ".t3").glob(
                "userdata/providers/antigravity/*/antigravity-acp/acp_token.json"
            )
        )
        if (Path(HOME_DIR) / ".t3").exists()
        else []
    ):
        payload = _read_json(token_file)
        if not isinstance(payload, dict):
            continue
        client_id = payload.get("client_id", "")
        client_secret = payload.get("client_secret", "")
        refresh_token = payload.get("refresh_token", "")
        if not all(
            isinstance(value, str) and value
            for value in (client_id, client_secret, refresh_token)
        ):
            continue
        code, refreshed = request_json(
            "https://oauth2.googleapis.com/token",
            {"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
            form={
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        if not 200 <= code < 300 or not isinstance(refreshed, dict):
            continue
        access_token = refreshed.get("access_token")
        if isinstance(access_token, str) and access_token:
            project = (
                payload.get("project_id")
                if isinstance(payload.get("project_id"), str)
                else ""
            )
            return access_token, project or ""
    return None


def _antigravity_native() -> ProviderUsage | None:
    usage_file = _env("ANTIGRAVITY_USAGE_FILE")
    if not usage_file:
        cache_home = Path(os.environ.get("XDG_CACHE_HOME", Path(HOME_DIR) / ".cache"))
        usage_file = str(cache_home / "dms-ai-quotas" / "antigravity-native.json")
    payload = _read_json(usage_file)
    if not isinstance(payload, dict):
        return None
    parsed = parse_antigravity_usage(payload)
    if parsed.status != "ok":
        return None
    parsed.captured_at = int(
        _num(payload.get("captured_at") or payload.get("capturedAt"))
        or parsed.captured_at
    )
    parsed.plan = _name(payload.get("plan")) or None
    parsed.extra.update(
        {"source": "native", "email": _name(payload.get("email")) or None}
    )
    return parsed


def _antigravity_api() -> ProviderUsage:
    provider_id = "antigravity"
    credentials = _antigravity_token()
    if not credentials:
        return _unavailable(
            provider_id,
            (
                "Antigravity is not signed in, or its sign-in expired. "
                "Use agy or T3 Code once."
            ),
        )
    access_token, project = credentials
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
        "User-Agent": ANTIGRAVITY_UA,
    }
    body = {"project": project} if project else {}
    buckets: list[dict] = []
    first_code = 0
    for host in ("daily-cloudcode-pa", "cloudcode-pa"):
        code, payload = request_json(
            f"https://{host}.googleapis.com/v1internal:retrieveUserQuotaSummary",
            headers,
            method="POST",
            json_body=body,
        )
        if not first_code:
            first_code = code
        if not 200 <= code < 300:
            continue
        incoming = payload if isinstance(payload, dict) else {}
        raw_buckets = [
            bucket
            for group in (
                incoming.get("groups") or [{"buckets": incoming.get("buckets", [])}]
            )
            if isinstance(group, dict)
            for bucket in (group.get("buckets") or [])
            if isinstance(bucket, dict)
        ]
        known_ids = {bucket.get("bucketId") for bucket in buckets}
        for bucket in raw_buckets:
            bucket_id = bucket.get("bucketId")
            remaining_fraction = _num(bucket.get("remainingFraction"))
            if (
                bucket.get("disabled") is True
                or not isinstance(bucket_id, str)
                or remaining_fraction is None
            ):
                continue
            if bucket_id in known_ids:
                continue
            reset_at = parse_timestamp(
                bucket.get("resetTime") or bucket.get("resetAt") or 0
            )
            window = bucket.get("window") or ""
            match = re.search(r"-(5h|weekly)$", bucket_id)
            window = window or (match.group(1) if match else "")
            window_length = {"5h": 18_000, "weekly": 604_800}.get(window)
            now = int(time.time())
            if (
                remaining_fraction == 1
                and bucket.get("description") is None
                and window_length is not None
                and abs(reset_at - now - window_length) <= 60
            ):
                reset_at = 0
            buckets.append(
                {
                    "bucketId": bucket_id,
                    "window": window,
                    "remainingFraction": remaining_fraction,
                    "resetAt": reset_at,
                    "disabled": bucket.get("disabled"),
                }
            )
            known_ids.add(bucket_id)
    if buckets:
        parsed = parse_antigravity_usage({"buckets": buckets})
        parsed.extra["source"] = "api"
        return parsed
    if 200 <= first_code < 300:
        return _failure(
            provider_id, "Antigravity did not return usable quota information."
        )
    if first_code == 401:
        return _failure(
            provider_id,
            "Antigravity sign-in expired. Use agy or T3 Code once.",
            reason="auth_expired",
        )
    if first_code == 403:
        return _failure(
            provider_id,
            "Antigravity quota access was denied for this account.",
            reason="access_denied",
        )
    return _http_failure(provider_id, first_code, "the Antigravity quota service")


def fetch_antigravity() -> ProviderUsage:
    native = _antigravity_native()
    api = _antigravity_api()
    if native and api.status == "ok":
        return native if native.captured_at >= api.captured_at else api
    if native:
        return native
    return api


PROVIDER_FETCHERS = {
    "claude": fetch_claude,
    "codex": fetch_codex,
    "copilot": fetch_copilot,
    "opencode": fetch_opencode,
    "zai": fetch_zai,
    "kimi": fetch_kimi,
    "deepseek": fetch_deepseek,
    "openrouter": fetch_openrouter,
    "mistral": fetch_mistral,
    "grok": fetch_grok,
    "antigravity": fetch_antigravity,
}
