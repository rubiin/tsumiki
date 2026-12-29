from typing import Literal, TypedDict

from .types import (
    Anchor,
    Data_Unit,
    Dock_Behavior,
    Layer,
    Location,
    Orientation,
    Osd_Type,
    Popover_Transition,
    Power_Options,
    Return_Type,
    Reveal_Animations,
    Slider_Type,
    Temperature_Unit,
    Time_Format,
    Title_Fallback,
    Weather_Provider,
    Widget_Mode,
    Wind_Speed_Unit,
)

# Common configuration fields that will be reused
BaseConfig = TypedDict("BaseConfig", {"tooltip": bool})

# Layout configuration
Layout = TypedDict(
    "Layout", {"left": list[str], "middle": list[str], "right": list[str]}
)

# WallPaper configuration
WallPaper = TypedDict(
    "WallPaper",
    {
        "label_format": str,
        "tooltip": bool,
    },
)

# Wallpaper module configuration
WallPaperModule = TypedDict(
    "WallPaperModule",
    {
        "backend": str,
        "directory": str,
        "sort": str,
        "tile_width": int,
        "tile_height": int,
        "tile_radius": int,
        "grid_columns": int,
    },
)

# Settings button configuration
Settings = TypedDict(
    "Settings",
    {
        "label_format": str,
        "tooltip": bool,
    },
)

# Power button configuration
PowerButton = TypedDict(
    "PowerButton",
    {
        "tooltip": bool,
        "items_per_row": int,
        "item_shortcuts": dict,
        "icon_size": int,
        "label_format": str,
        "confirm": bool,
        "buttons": dict[
            dict[
                Power_Options,
                str,
            ],
            str,
        ],
    },
)

# HyprSunset configuration
HyprSunset = TypedDict(
    "HyprSunset",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "temperature": str,
        "gamma": int,
        "enabled_icon": str,
        "disabled_icon": str,
    },
)

# TaskBar configuration
TaskBar = TypedDict(
    "TaskBar",
    {
        "icon_size": int,
        "ignored": list[str],
        "tooltip": bool,
        "show_current_workspace_only": bool,
        "hide_special_workspace_apps": bool,
    },
)

# SystemTray configuration
SystemTray = TypedDict(
    "SystemTray",
    {
        "icon_size": int,
        "ignored": list[str],
        "hidden": list[str],
        "overrides": dict[str, str],
        "hide_when_empty": bool,
        "tooltip": bool,
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
)


# HyprIdle configuration
HyprIdle = TypedDict(
    "HyprIdle",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "enabled_icon": str,
        "disabled_icon": str,
    },
)

# Window Count configuration
WindowCount = TypedDict(
    "WindowCount",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "hide_when_zero": bool,
    },
)

# Battery configuration
Battery = TypedDict(
    "Battery",
    {
        "tooltip": bool,
        "label_format": str,
        "full_battery_level": int,
        "hide_when_missing": bool,
        "notifications": dict,
        "hide_percent_when_full": bool,
    },
)

# ClickCounter configuration
ClickCounter = TypedDict("ClickCounter", {"count": int, "tooltip": bool})

# StopWatch configuration
StopWatch = TypedDict(
    "StopWatch",
    {
        "stopped_icon": str,
        "running_icon": str,
    },
)

Notification_Timeout = TypedDict(
    "Notification_Timeout",
    {
        "low": int,
        "normal": int,
        "critical": int,
    },
)


Notification_Persist = TypedDict(
    "Notification_Persist",
    {
        "enabled": bool,
        "low": bool,
        "normal": bool,
        "critical": bool,
        "max_count": int,
    },
)


Notification_Throttle_PerApp = TypedDict(
    "Notification_Throttle_PerApp",
    {
        "window_ms": int,
        "max_count": int,
    },
)


Notification_Throttle = TypedDict(
    "Notification_Throttle",
    {
        "enabled": bool,
        "window_ms": int,
        "max_count": int,
        "per_app": dict[str, Notification_Throttle_PerApp],
    },
)

# Notification configuration
Notification = TypedDict(
    "Notification",
    {
        "enabled": bool,
        "ignored": list[str],
        "timeout": Notification_Timeout,
        "max_lines": int,
        "max_expanded_lines": int,
        "anchor": Anchor,
        "layer": Layer,
        "auto_dismiss": bool,
        "respect_expire": bool,
        "persist": Notification_Persist,
        "play_sound": bool,
        "sound_file": str,
        "dismiss_on_hover": bool,
        "max_actions": int,
        "copy_code_action": bool,
        "show_timestamp": bool,
        "timestamp_format": str,
        "per_app_limits": dict[str, int],
        "throttle": Notification_Throttle,
        "transition_type": Reveal_Animations,
        "transition_duration": int,
        "icon_size": int,
    },
)

# DesktopClock configuration
DesktopClock = TypedDict(
    "DesktopClock",
    {
        "enabled": bool,
        "anchor": Anchor,
        "layer": Layer,
        "date_format": str,
        "time_format": str,
        "type": str,
        "cookie_size": int,
        "cookie_sides": int,
        "cookie_dial_style": str,
        "cookie_hour_hand_style": str,
        "cookie_minute_hand_style": str,
        "cookie_second_hand_style": str,
        "cookie_date_style": str,
        "cookie_show_seconds": bool,
        "cookie_show_hour_marks": bool,
        "cookie_background_opacity": float,
        "cookie_widget_scale": float,
    },
)

MarketsModule = TypedDict(
    "MarketsModule", {"enabled": bool, "anchor": Anchor, "layer": Layer}
)

# Quotes configuration
DesktopQuotes = TypedDict(
    "DesktopQuotes",
    {
        "enabled": bool,
        "anchor": Anchor,
        "layer": Layer,
        "interval": int,
    },
)


# DesktopNotes configuration
DesktopNotes = TypedDict(
    "DesktopNotes",
    {
        "enabled": bool,
        "layer": Layer,
        "note_width": int,
        "note_height": int,
        "save_delay": int,
        "tooltip": bool,
    },
)


# ActivateLinux configuration
ActivateLinux = TypedDict(
    "ActivateLinux",
    {
        "enabled": bool,
        "anchor": Anchor,
        "layer": Layer,
    },
)


# Overview configuration
Overview = TypedDict(
    "Overview",
    {
        "enabled": bool,
        "anchor": Anchor,
        "layer": Layer,
        "transition_type": Reveal_Animations,
        "transition_duration": int,
        "scale": float,
    },
)

# Cheatsheet overlay module configuration
CheatsheetModule = TypedDict(
    "CheatsheetModule",
    {
        "enabled": bool,
        "anchor": Anchor,
        "layer": Layer,
        "title": str,
        "icon": str,
        "refresh_icon": str,
        "close_icon": str,
        "columns": int,
        "groups_per_page": int,
        "column_width": int,
        "key_width": int,
        "column_spacing": int,
        "section_spacing": int,
        "key_spacing": int,
        "entry_spacing": int,
        "accent_keys": list,
        "transition_type": Reveal_Animations,
        "transition_duration": int,
        "sections": list,
    },
    total=False,
)

# ScreenCorners configuration
ScreenCorners = TypedDict(
    "ScreenCorners",
    {"enabled": bool, "size": int},
)

# OSD configuration
OSD = TypedDict(
    "Osd",
    {
        "enabled": bool,
        "timeout": int,
        "anchor": Anchor,
        "layer": Layer,
        "percentage": bool,
        "orientation": Orientation,
        "style": str,
        "icon_size": int,
        "transition_type": Reveal_Animations,
        "transition_duration": int,
        "osds": list[Osd_Type],
    },
)

# Dock configuration
Dock = TypedDict(
    "Dock",
    {
        "enabled": bool,
        "tooltip": bool,
        "orientation": Orientation,
        "behavior": Dock_Behavior,
        "show_launcher": bool,
        "launcher_position": str,
        "icon_size": int,
        "preview_apps": bool,
        "preview_size": list[int],
        "show_when_no_windows": bool,
        "hide_special_workspace_apps": bool,
        "group_apps": bool,
        "truncation_size": int,
        "bezels": bool,
        "bezel_size": int,
        "ignored": list[str],
        "layer": Layer,
    },
)

# Launcher configuration
Launcher = TypedDict(
    "Launcher",
    {
        "enabled": bool,
        "tooltip": bool,
        "icon_size": int,
        "ignored": list[str],
        "plugins_enabled": bool,
        "plugins_dir": str,
        "plugins": list[str],
        "anchor": Anchor,
        "width": int,
        "height": int,
        "layout": str,
        "grid_columns": int,
        "grid_spacing": int,
        "fuzzy_match_threshold": float,
        "min_grid_item_size": int,
        "frequent_limit": int,
        "pinned_limit": int,
    },
)

Bar = TypedDict(
    "Bar",
    {
        "location": Location,
        "layer": Layer,
        "exclusive": bool,
        "auto_hide": bool,
        "auto_hide_timeout": int,
    },
)

# Screenkey configuration
Screenkey = TypedDict(
    "Screenkey",
    {
        "enabled": bool,
        "visualizer_enabled": bool,
        "fade_timeout": int,
        "layer": Layer,
        "anchor": Anchor,
        "char_limit": int,
        "history_limit": int,
        "custom_separator": str,
        "show_shortcuts": bool,
        "show_normal_keys": bool,
        "show_mouse_clicks": bool,
        "show_modifier_status": bool,
        "show_only_modifiers": bool,
        "ignore_filter_keys": bool,
        "mac_symbols": bool,
        "selected_device": str,
    },
)

Polkit = TypedDict(
    "Polkit",
    {
        "enabled": bool,
        "layer": Layer,
        "width": int,
        "icon_size": int,
        "show_details": bool,
        "auth_timeout": int,
    },
)

# Modules configuration
Modules = TypedDict(
    "Modules",
    {
        "wallpaper": WallPaperModule,
        "dock": Dock,
        "bar": Bar,
        "markets": MarketsModule,
        "desktop_quotes": DesktopQuotes,
        "desktop_notes": DesktopNotes,
        "osd": OSD,
        "desktop_clock": DesktopClock,
        "screen_corners": ScreenCorners,
        "notification": Notification,
        "launcher": Launcher,
        "screenkey": Screenkey,
        "polkit": Polkit,
        "activate_linux": ActivateLinux,
        "overview": Overview,
        "cheatsheet": CheatsheetModule,
    },
)

Popover = TypedDict(
    "Popover",
    {
        "transition_type": Popover_Transition,
        "animation": bool,
        "close_on_escape": bool,
        "close_delay": int,
        "bezel": bool,
        "bezel_size": int,
        "bar_gap": int,
        "window_pool_size": int,
    },
)

# Bar configuration
General = TypedDict(
    "General",
    {
        "check_updates": bool,
        "debug": bool,
        "monitor_styles": bool,
        "auto_restart": bool,
        "restart_delay": int,
        "multi_monitor": bool,
        "tooltips": bool,
        "language": str,
        "popover": Popover,
    },
)

# Cpu configuration
Cpu = TypedDict(
    "Cpu",
    {
        **BaseConfig.__annotations__,
        "mode": Widget_Mode,
        "label_format": str,
        "sensor": str,
        "temperature_unit": Temperature_Unit,
        "round": bool,
        "graph_length": int,
    },
)

# Mpris configuration
Mpris = TypedDict(
    "Mpris",
    {
        **BaseConfig.__annotations__,
        "truncation_size": int,
        "label_format": str,
        "hide_when_no_player": bool,
        "ignore": list[str],
        "player_priority": list[str],
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
)

# Memory configuration
Memory = TypedDict(
    "Memory",
    {
        **BaseConfig.__annotations__,
        "mode": Widget_Mode,
        "label_format": str,
        "graph_length": int,
        "unit": Data_Unit,
    },
)

Gpu = TypedDict(
    "Gpu",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "mode": Widget_Mode,
        "graph_length": int,
    },
)

# Submap configuration
Submap = TypedDict(
    "Submap",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "hide_on_default": bool,
    },
)

# Network configuration
NetworkUsage = TypedDict(
    "NetworkUsage",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "upload": bool,
        "download": bool,
        "upload_threshold": int,
        "download_threshold": int,
        "interval": int,
        "kb_digits": int,
        "mb_digits": int,
        "compact_mode": bool,
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
)

# Storage configuration
Storage = TypedDict(
    "Storage",
    {
        "mode": Widget_Mode,
        "tooltip": bool,
        "label_format": str,
        "path": str,
        "graph_length": int,
        "unit": Data_Unit,
    },
)

# Workspaces configuration
Workspaces = TypedDict(
    "Workspaces",
    {
        "count": int,
        "hide_unoccupied": bool,
        "label_format": str,
        "ignored": list[int],
        "icon_map": dict,
        "reverse_scroll": bool,
        "style": str,
        "empty_scroll": bool,
        "show_special": bool,
        "show_urgent": bool,
    },
)

# WindowTitle configuration
WindowTitle = TypedDict(
    "WindowTitle",
    {
        "icon": bool,
        "tooltip": bool,
        "truncation": bool,
        "truncation_size": int,
        "mappings": bool,
        "title_map": list[dict[str, str]],
        "fallback": Title_Fallback,
        "fallback_icon": str,
    },
)

# AI usage configuration
AIUsage = TypedDict(
    "AIUsage",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "refresh_interval": int,
        "show_reset": bool,
        "reset_countdown": bool,
        "providers": dict[str, bool],
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
)

# Updates configuration
Updates = TypedDict(
    "Updates",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "pad_zero": bool,
        "available_icon": str,
        "no_updates_icon": str,
        "os": Literal["auto", "arch", "ubuntu", "fedora", "suse"],
        "hover_reveal": bool,
        "reveal_duration": int,
        "terminal": str,
        "auto_hide": bool,
        "interval": int,
        "tooltip": bool,
        "flatpak": bool,
        "snap": bool,
        "brew": bool,
        "mise": bool,
    },
)

# Bluetooth configuration
BlueTooth = TypedDict(
    "BlueTooth",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "enabled_icon": str,
        "disabled_icon": str,
    },
)

# Weather configuration
Weather = TypedDict(
    "Weather",
    {
        **BaseConfig.__annotations__,
        "location": str,
        "interval": int,
        "expanded": bool,
        "temperature_unit": Temperature_Unit,
        "wind_speed_unit": Wind_Speed_Unit,
        "time_format": Time_Format,
        "label_format": str,
        "hover_reveal": bool,
        "reveal_duration": int,
        "provider": Weather_Provider,
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
)

Launcher_Button = TypedDict("LauncherButton", {"tooltip": bool, "label_format": str})

# Keyboard configuration
Keyboard = TypedDict(
    "Keyboard",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "language_name_map": dict[str, str],
    },
)

# MicroPhone configuration
MicroPhone = TypedDict(
    "MicroPhone",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "icon_active": str,
        "icon_muted": str,
    },
)

# Cava configuration
Cava = TypedDict(
    "Cava",
    {
        "bars": int,
        "color": str,
        "framerate": int,
        "noise_reduction": int,
        "bar_width": int,
        "bar_gap": int,
        "low_cutoff": int,
        "high_cutoff": int,
        "source": str,
        "input": str,
        "monstercat": int,
    },
)

# Overview configuration
Overview_Button = TypedDict(
    "Overview_Button", {**BaseConfig.__annotations__, "label_format": str}
)


ClipBoard = TypedDict(
    "ClipBoard",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "enable_pinning": bool,
        "show_images": bool,
        "item_tooltip": bool,
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
)

Kanban = TypedDict(
    "kanban",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
)

Todoist = TypedDict(
    "todoist",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "count_mode": str,
        "max_items": int,
        "max_text_length": int,
    },
)

EmojiPicker = TypedDict(
    "emoji_picker",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "per_row": int,
        "per_column": int,
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
)


# DateTime configuration
DateTimeNotification = TypedDict(
    "DateTimeNotification",
    {
        "enabled": bool,
        "hide_count_on_zero": bool,
        "count": bool,
    },
)

# DateTimeMenu configuration
DateTimeMenu = TypedDict(
    "DateTimeMenu",
    {
        "date_format": str,
        "label_format": str,
        "notification": DateTimeNotification,
        "calendar": bool,
        "hover_reveal": bool,
        "clock_format": str,
        "dropdown_show_seconds": bool,
        "reveal_duration": int,
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
)


# Custom Widget configuration (Waybar-compatible)
CustomWidgetConfig = TypedDict(
    "CustomWidgetConfig",
    {
        "id": str,
        "exec": str,
        "exec_if": str,
        "hide_empty_text": bool,
        "exec_on_event": bool,
        "interval": int,
        "return_type": Return_Type,
        "label_format": str,
        "tooltip_text": str,
        "max_length": int,
        "min_length": int,
        "rotate": int,
        "tooltip": bool,
        "tooltip_format": str,
        "on_click": str,
        "on_click_right": str,
        "on_click_middle": str,
        "on_scroll_up": str,
        "on_scroll_down": str,
        "signal": int,
        "restart_interval": int,
        "format_icons": dict[str, str],
    },
    total=False,
)

# World clock configuration
WorldClock = TypedDict(
    "WorldClock",
    {
        "label_format": str,
        "timezones": list[str],
        "use_24hr": bool,
    },
)

# ThemeSwitcher configuration
ThemeSwitcher = TypedDict("ThemeSwitcher", {"label_format": str, "notify": bool})

# USB manager configuration
USBManager = TypedDict(
    "USBManager",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "min_size_gb": float,
        "ignored_filesystems": list[str],
        "ignored_labels": list[str],
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
)

# Hyprpicker configuration
HyprPicker = TypedDict(
    "HyprPicker",
    {**BaseConfig.__annotations__, "label_format": str, "quiet": bool},
)

# OCR configuration
OCR = TypedDict(
    "OCR",
    {**BaseConfig.__annotations__, "quiet": bool, "label_format": str},
)

Collapsible_Group = TypedDict(
    "Collapsible_Group",
    {
        "widgets": list[str],
        "id": str,
        "spacing": int,
        "label_format": str,
        "tooltip": str,
        "style_classes": list[str],
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
    total=False,
)


Widget_Groups = list[
    TypedDict(
        "WidgetGroup",
        {
            "widgets": list[str],
            "id": str,
            "spacing": int,
            "style_classes": list[str],
            "hover_reveal": bool,
            "reveal_duration": int,
            "revealer_icon": str,
        },
    )
]


# Media configuration
Media = TypedDict(
    "Media",
    {
        "ignore": list[str],
        "truncation_size": int,
        "show_album": bool,
        "show_artist": bool,
        "show_player_icon": bool,
        "show_time": bool,
        "show_time_tooltip": bool,
        "hide_when_stopped": bool,
    },
)

# User configuration for QuickSettings
UserConfig = TypedDict(
    "UserConfig",
    {
        "image": str,
        "name": str,
        "distro_icon": bool,
    },
)


ControlsConfig = TypedDict(
    "Controls",
    {
        "sliders": list[Slider_Type],
    },
)

# QuickSettings configuration
QuickSettings = TypedDict(
    "QuickSettings",
    {
        "media": Media,
        "tooltip": bool,
        "wifi_list_height": int,
        "user": UserConfig,
        "controls": ControlsConfig,
        "toggles": list[str],
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
)


# Cheatsheet configuration
Cheatsheet = TypedDict(
    "Cheatsheet",
    {
        "label_format": str,
        "tooltip": bool,
    },
)

# Cloudflare WARP configuration
CloudflareWarp = TypedDict(
    "CloudflareWarp",
    {
        "tooltip": bool,
        "label_format": str,
        "connected_icon": str,
        "disconnected_icon": str,
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
)

# DNS switcher configuration
DNSSwitcher = TypedDict(
    "DNSSwitcher",
    {
        "tooltip": bool,
        "label_format": str,
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
)

# Language configuration
Language = TypedDict(
    "Language",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "truncation_size": int,
    },
)

# Volume configuration
Volume = TypedDict(
    "Volume",
    {
        **BaseConfig.__annotations__,
        "step_size": int,
        "icon_muted": str,
        "level_icons": list[str],
    },
)

# Brightness configuration
Brightness = TypedDict(
    "Brightness",
    {
        **BaseConfig.__annotations__,
        "step_size": int,
        "level_icons": list[str],
    },
)


# Recording configuration
Recording = TypedDict(
    "Recording",
    {
        "path": str,
        "delayed": bool,
        "delayed_timeout": int,
        "tooltip": bool,
        "audio": bool,
    },
)

IpMonitor = TypedDict(
    "IpMonitor",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
)


Pomodoro = TypedDict(
    "Pomodoro",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
)


AmbientSounds = TypedDict(
    "AmbientSounds",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "default_volume": int,
        "volume_step": int,
        "middle_click_preset": str,
        "sleep_timer": bool,
        "sleep_timer_minutes": int,
        "auto_start": str,
        "auto_start_preset": str,
        "auto_start_sounds": list[str],
        "startup_delay": int,
    },
)


GitHubTray = TypedDict(
    "GitHubTray",
    {
        **BaseConfig.__annotations__,
        "label_format": str,
        "username": str,
        "hostname": str,
        "avatar_size": int,
        "default_tab": str,
        "max_repos": int,
        "sort_by": str,
        "sort_order": str,
        "own_repos_only": bool,
        "cache_ttl": int,
        "notification_interval": int,
        "workflow_runs_max": int,
        "notifications_per_page": int,
        "show_notifications": bool,
        "notify_reasons": dict,
        "alerts": dict,
        "local_editor": str,
        "local_projects": dict,
        "left_click": str,
        "right_click": str,
        "middle_click": str,
    },
)


# ScreenShot configuration
ScreenShot = TypedDict(
    "ScreenShot",
    {
        "path": str,
        "tooltip": bool,
        "label_format": str,
        "annotation": bool,
        "capture_sound": bool,
        "delayed": bool,
        "delayed_timeout": int,
    },
)

# Breathe configuration
Breathe = TypedDict(
    "Breathe",
    {"tooltip": bool, "label_format": str},
)


Markets = TypedDict(
    "Markets",
    {
        "currency": str,
        "interval": int,
        "wallet_interval": int,
        "notify_tx": bool,
        "widget_coin": str,
        "tooltip": bool,
    },
)


class Widgets(TypedDict):
    """Configuration for all widgets in the bar"""

    ai_usage: AIUsage
    battery: Battery
    settings: Settings
    bluetooth: BlueTooth
    breathe: Breathe
    brightness: Brightness
    cava: Cava
    cheatsheet: Cheatsheet
    click_counter: ClickCounter
    cpu: Cpu
    custom_widget: list[CustomWidgetConfig]
    emoji_picker: EmojiPicker
    kanban: Kanban
    todoist: Todoist
    date_time: DateTimeMenu
    hypridle: HyprIdle
    hyprsunset: HyprSunset
    hyprpicker: HyprPicker
    launcher_button: Launcher_Button
    keyboard: Keyboard
    language: Language
    gpu: Gpu
    memory: Memory
    microphone: MicroPhone
    mpris: Mpris
    network_usage: NetworkUsage
    ocr: OCR
    ip_monitor: IpMonitor
    pomodoro: Pomodoro
    ambient_sounds: AmbientSounds
    overview_button: Overview_Button
    wallpaper: WallPaper
    power: PowerButton
    quick_settings: QuickSettings
    recorder: Recording
    screenshot: ScreenShot
    stopwatch: StopWatch
    storage: Storage
    system_tray: SystemTray
    submap: Submap
    taskbar: TaskBar
    github_tray: GitHubTray
    theme_switcher: ThemeSwitcher
    usb_manager: USBManager
    updates: Updates
    volume: Volume
    markets: Markets
    weather: Weather
    window_title: WindowTitle
    window_count: WindowCount
    workspaces: Workspaces
    world_clock: WorldClock
    clipboard: ClipBoard
    cloudflare_warp: CloudflareWarp
    dns_switcher: DNSSwitcher


class BarConfig(TypedDict):
    """Main configuration that includes all other configurations"""

    widgets: Widgets
    layout: Layout
    modules: Modules
    general: General
    collapsible_groups: list[Collapsible_Group]
    widget_groups: Widget_Groups
