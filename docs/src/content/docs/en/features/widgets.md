---
title: Widgets Reference
description: Complete configuration reference for all Tsumiki widgets
sidebar:
  order: 1
---

This page documents every widget available in Tsumiki, its configuration options, defaults, and behavior.

Widgets are configured under `[widgets.<name>]` in `config.toml` and placed in the bar via `layout` sections.

## Panel labels

`label_format` is the whole panel label. The widget renders one label and there is no separate `icon` key: the glyph is written directly into `label_format` as a literal character. Any literal text in the string is kept, so the text next to a glyph is part of the format rather than a separate toggle.

A widget whose glyph changes with state — Bluetooth, microphone mute, the update count, the WARP connection — supplies that glyph itself. By default it leads the label; a template can instead place it anywhere with `{icon}`.

```toml
label_format = "󰌌 {layout}" # a fixed glyph plus literal text
label_format = "🍅" # a fixed glyph only
label_format = "Settings" # text only, no glyph
label_format = "" # nothing at all
label_format = "{temperature} {icon}" # a live glyph after the text
```

This replaced the old per-widget `show_icon` boolean and the `label` / `label_text` keys, none of which are read any more — a config that still sets `show_icon` logs a warning at startup and falls back to the default.

`{icon}` resolves to the widget's live glyph on the widgets that render one: `weather`, `updates`, `date_time`, `bluetooth`, `microphone`, `cloudflare_warp`, `hypridle`, `hyprsunset` and `battery`. Every other widget writes its glyph straight into `label_format` as a literal character. Widgets that print live values declare fields for them: `mpris` (`{title}`, `{artist}`, `{album}`, `{name}`), `weather` (`{icon}`, `{location}`, `{temperature}`, `{condition}`, `{humidity}`, `{wind_speed}`, `{sunrise}`, `{sunset}`), `date_time` (`{icon}`, `{datetime}`), `network_usage` (`{upload}`, `{download}`), `window_count` (`{count}`), `workspaces` (`{id}`), `updates` (`{icon}`, `{total}`), `hypridle`, `hyprsunset`, `bluetooth`, `microphone` and `cloudflare_warp` (`{icon}`, `{state}`), `dns_switcher` (`{current_dns}`), `ocr` (`{lang}`), `keyboard` (`{layout}`, `{caps_state}`, `{num_state}`), `language` (`{language}`), `submap` (`{submap}`), `theme_switcher` (`{theme}`), `usb_manager` (`{count}`), `github_tray` (`{unread}`) and `battery` (`{icon}`, `{percent}`, `{time_remaining}`, `{capacity}`, `{temperature}`, `{state}`).

Indexed entries follow the same rule: a `[[collapsible_groups]]` toggle button labels itself with `label_format`, with its glyph written straight into the string.

---

## System Information Widgets

### CPU

Displays CPU usage with multiple display modes.

```toml
[widgets.cpu]
label_format = ""
tooltip = true
round = true
temperature_unit = "celsius"
sensor = "acpitz"
mode = "graph" # "label" | "graph" | "circular"
graph_length = 4
```

- **`mode`**: Display style — `label` shows percentage text, `graph` shows a sparkline, `circular` shows a circular progress ring.
- **`graph_length`**: Number of data points for the sparkline graph.
- **`sensor`**: Thermal zone sensor path (e.g. `acpitz`, `k10temp`). Leave empty for auto-detect.

### Memory

Displays memory usage with multiple display modes.

```toml
[widgets.memory]
label_format = ""
tooltip = true
mode = "label" # "label" | "graph" | "circular"
graph_length = 4
unit = "gb" # Display unit for memory values
```

### GPU

Displays GPU usage (supports AMD via `amdgpu` and NVIDIA via `nvidia-smi`).

```toml
[widgets.gpu]
label_format = ""
tooltip = true
mode = "circular" # "label" | "graph" | "circular"
graph_length = 4
```

### Storage

Displays disk usage for a given path.

```toml
[widgets.storage]
path = "/"
label_format = "󰋊"
mode = "label" # "label" | "graph" | "circular"
tooltip = true
graph_length = 4
unit = "gb"
```

### Network Usage

Monitors real-time network upload/download speeds.

```toml
[widgets.network_usage]
tooltip = true
label_format = "{upload}   {download} "
upload_threshold = 1024
download_threshold = 1024
kb_digits = 0
mb_digits = 2
interval = 2000 # Polling interval in milliseconds
```

Variables available in `label_format`: `{upload}`, `{download}`.

### AI Usage

Shows usage percentages and balances for Claude, Codex, GitHub Copilot, OpenCode Go, Z.ai, Kimi, DeepSeek, OpenRouter, Mistral, Grok, and Antigravity.

```toml
[widgets.ai_usage]
label_format = "AI {worst}" # {claude} {codex} {copilot} {opencode} {zai} {kimi} {deepseek} {openrouter} {mistral} {grok} {antigravity}}
tooltip = true
refresh_interval = 60 # 30-300 seconds
show_reset = true
reset_countdown = false

[widgets.ai_usage.providers]
claude = true
codex = true
copilot = true
opencode = true
zai = true
kimi = true
deepseek = true
openrouter = true
mistral = true
grok = true
antigravity = true
```

Credentials come from provider environment variables or existing CLI logins; see `docs/superpowers/specs/2026-12-07-ai-usage-design.md` for provider-specific keys. `{worst}` renders highest available usage percentage; `{worst_provider}` renders its provider; `{available}` renders available provider count. Unknown fields render empty. Panel label percentages show **used**; the popover shows **remaining** and selects one provider at a time. Balance-only providers render money in the popover. Add `ai_usage` to a bar `layout` section to show it.

### Markets

BitDjinn-style market tracker with an attached dashboard popover.

```toml
[widgets.markets]
coin_currency = "usd" # currency for dashboard coin prices; accepts all codes listed below
exchange_currency = "usd" # base currency for exchange rates; accepts codes below except USDT and USDC
label_currency = "usd" # currency used to compare {symbol} in the bar label
symbol = "BTC" # initial {symbol} value; coin symbol or currency code
interval = 60 # market and currency polling interval, clamped to 30-600 seconds
label_format = "{symbol} {price} {change}" # any literal text plus the fields below
tooltip = true
```

`coin_currency` sets the currency for coin prices in the dashboard. `exchange_currency` sets the base currency for the Currency tab. `label_currency` sets the currency used to compare the selected symbol in the bar label. The old `currency` key is removed; use these keys instead.

`symbol` sets the initial coin or currency used by `{symbol}`, `{name}`, `{price}`, and `{change}`. Use an uppercase coin symbol or a currency code from the lists below. Currency codes can be uppercase or lowercase, for example `NPR` or `npr`. Scroll changes it for the current session.

`label_format` fields for the selected coin or currency:

- `{symbol}` — coin ticker or currency code, for example `BTC` or `EUR`.
- `{name}` — coin or currency name, for example `Bitcoin` or `Euro`.
- `{price}` — value of one unit in `label_currency`, for example `$48,360.00` for a coin or `$1.09` for `EUR`.
- `{change}` — 24-hour change, for example `+2.50%` or `-1.20%`.

Missing values show `--`. The default template is `"{symbol} {price} {change}"`. Any other text is kept as written, for example `label_format = "{name}: {price}"`.

- Left click opens a 480×560 attached dashboard.
- Scroll on the bar pill cycles through the fixed eight coins and supported currencies; this selection is runtime-only and does not change the `symbol` config or `label_format`.
- Dashboard tabs:
  - **Coins**: search, price/change cards, and sparklines with a currency picker dropdown; prices are converted to the selected currency.
  - **Currency**: Wise exchange rates against a selectable base currency across major and regional currencies (including NZD and NPR) with search, rate cards, 24-hour change, and sparklines. The base currency starts from `exchange_currency`, can be changed from a dropdown in the Currency tab, and is saved with the widget state.
- Refresh actions delegate to the shared markets service.

Valid `coin_currency` and `label_currency` codes and their display symbols: `USD` ($), `AED` (Dh), `AUD` (A$), `BDT` (৳), `BRL` (R$), `CAD` (C$), `CHF` (Fr), `CNY` (¥), `CZK` (Kč), `DKK` (kr), `EGP` (E£), `EUR` (€), `GBP` (£), `HKD` (HK$), `HUF` (Ft), `IDR` (Rp), `ILS` (₪), `INR` (₹), `JPY` (¥), `KES` (KSh), `KRW` (₩), `LKR` (Rs), `MXN` (MX$), `MYR` (RM), `NGN` (₦), `NOK` (kr), `NPR` (Rs), `NZD` (NZ$), `PHP` (₱), `PKR` (Rs), `PLN` (zł), `SAR` (SR), `SEK` (kr), `SGD` (S$), `THB` (฿), `TRY` (₺), `VND` (₫), `ZAR` (R), `USDT` ($), `USDC` ($).

Valid `symbol` values and `{symbol}` values: coin symbols `BTC`, `ETH`, `SOL`, `BNB`, `XRP`, `DOGE`, `USDT`, `USDC`, plus all currency codes listed above in uppercase or lowercase.

### Updates

Checks for system package updates (Arch Linux, Flatpak, Snap, Homebrew).

```toml
[widgets.updates]
label_format = "{total}"
pad_zero = true
available_icon = "󰏗"
no_updates_icon = "󰏖"
os = "arch"
hover_reveal = false
reveal_duration = 500
interval = 3600 # Refresh interval in seconds
tooltip = true
terminal = "kitty"
auto_hide = false
flatpak = true
snap = false
brew = false
```

- **`label_format`**: Variables available: `{icon}` (the live update glyph) and `{total}` (the update count).
- **`pad_zero`**: Zero-pads `{total}` to two digits (`05`); zero itself stays `0`.
- **`interval`**: Polling interval in seconds (default: 3600 = 1 hour).
- **`os`**: Distribution for native package checking (supports `arch`, `fedora`, `ubuntu`).
- **`flatpak`/`snap`/`brew`**: Enable checking for these package formats.
- **`hover_reveal`**: Hide the count behind a revealer that slides open on hover (default: `false`). The icon stays visible unless `label_format` places it with `{icon}`.
- **`reveal_duration`**: Hover-reveal transition in milliseconds (default: `500`).

---

## Hardware & Power Widgets

### Battery

Shows battery level with notifications.

```toml
[widgets.battery]
full_battery_level = 100
hide_percent_when_full = true
hide_when_missing = true
tooltip = true
label_format = "{percent}"

[widgets.battery.notifications]

[widgets.battery.notifications.low_battery]
enabled = false
threshold = 10
message = "" # {percent} placeholder supported

[widgets.battery.notifications.full_battery]
enabled = false
message = ""

[widgets.battery.notifications.charging]
enabled = false
message = ""

[widgets.battery.notifications.unplugged]
enabled = false
message = ""
```

Variables available in `label_format`: `{icon}`, `{percent}`, `{time_remaining}`, `{capacity}` (battery health), `{temperature}`, `{state}` (`full` / `charging` / `discharging` / `unknown`). The level glyph fills `{icon}` where placed and otherwise leads the label.

#### Notification options

Each notification type is a separate table with the following fields:

| Field       | Types              | Description                                                                                           |
| ----------- | ------------------ | ----------------------------------------------------------------------------------------------------- |
| `enabled`   | all                | Whether to show this notification.                                                                    |
| `threshold` | `low_battery` only | Battery percentage that triggers the low-battery alert (default: `10`).                               |
| `message`   | all                | Custom body text. Supports `{percent}` placeholder. Falls back to the default i18n string when empty. |

**Notification types:**

- **`low_battery`** -- Fires when the battery drops to or below `threshold` while discharging.
- **`full_battery`** -- Fires when the charger is unplugged and the battery is at 100%.
- **`charging`** -- Fires when the charger is plugged in.
- **`unplugged`** -- Fires when the charger is disconnected (and the battery is not full).

### Volume

Controls system audio output volume.

```toml
[widgets.volume]
tooltip = true
step_size = 5
icon_muted = "󰝟"
level_icons = ["󰕿", "󰖀", "󰕾", "󱄠"]
```

Click to toggle mute, scroll to adjust volume. `level_icons` maps low to maximum output volume.

### Brightness

Controls screen and keyboard brightness.

```toml
[widgets.brightness]
tooltip = true
step_size = 5
level_icons = ["󰃞", "󰃝", "󰃟", "󰃠"]
```

Requires `brightnessctl`. Click to toggle, scroll to adjust. `level_icons` maps low to maximum brightness.

### Bluetooth

Manages Bluetooth connections and visibility.

```toml
[widgets.bluetooth]
label_format = ""
tooltip = true
enabled_icon = "󰂱"
disabled_icon = "󰂲"
```

Supports the `{icon}` and `{state}` fields (`"on"` / `"off"`); `enabled_icon` and `disabled_icon` set the glyph.

Opens a popover to manage paired devices and toggle Bluetooth.

### Microphone

Shows microphone status and muting.

```toml
[widgets.microphone]
tooltip = true
label_format = ""
icon_active = ""
icon_muted = ""
```

Supports the `{icon}` and `{state}` fields (`"muted"` / `"on"`); `icon_active` and `icon_muted` set the glyph.

Click to toggle microphone mute.

### Power Button

System power menu with shutdown, reboot, suspend, hibernate, lock, and logout.

```toml
[widgets.power]
tooltip = true
items_per_row = 3
icon_size = 100
label_format = ""
confirm = true

[widgets.power.item_shortcuts]
shutdown = "s"
reboot = "r"
hibernate = "h"
suspend = "u"
lock = "l"
logout = "o"

[widgets.power.buttons]
shutdown = "systemctl poweroff"
reboot = "systemctl reboot"
hibernate = "systemctl hibernate"
suspend = "systemctl suspend"
lock = "loginctl lock-session"
logout = "loginctl terminate-user $USER"
```

- **`confirm`**: Shows a confirmation dialog before executing power actions.
- **`item_shortcuts`**: Keyboard shortcuts for power menu items.

### Hypridle

Hold a logind idle inhibitor so the screen stays awake; hypridle honours it.
The hypridle daemon must already be running. The same toggle is available in
quick settings.

```toml
[widgets.hypridle]
enabled_icon = ""
label_format = "{state}"
disabled_icon = ""
tooltip = true
```

Supports the `{icon}` and `{state}` fields; `enabled_icon` and `disabled_icon` set the glyph.

### Hyprsunset

Toggle blue-light filter (night mode) via Hyprsunset.

```toml
[widgets.hyprsunset]
temperature = "2800k"
gamma = 100
enabled_icon = "󱩌"
label_format = "{state}"
disabled_icon = "󰛨"
tooltip = true
```

Supports the `{icon}` and `{state}` fields; `enabled_icon` and `disabled_icon` set the glyph.

### Hyprpicker

Color picker that captures a color from the screen.

```toml
[widgets.hyprpicker]
tooltip = true
quiet = false
label_format = ""
```

The selected color is copied to clipboard. In quiet mode, no notification is shown.

---

## Desktop & Workspace Widgets

### Workspaces

Displays virtual desktops with click/scroll switching. See the [full Workspaces documentation](/en/features/workspaces) for details.

```toml
[widgets.workspaces]
count = 10
hide_unoccupied = true
ignored = [-99]
reverse_scroll = false
style = "numbered" # "numbered" | "pill" | "icon" | "default" | "underline" | "bubble"
empty_scroll = false
label_format = "{id}"
icon_map = {}
show_special = false
show_urgent = false
```

- **`style`**: Choose from `numbered`, `pill`, `icon`, `default`, `underline`, or `bubble`.
- **`icon_map`**: Map workspace IDs to custom icons: `{ "1": "", "2": "" }`.
- **`label_format`**: Format string with `{id}` variable.
- **`show_special`**: Show special workspaces (negative IDs). Set to `false` to hide them.
- **`show_urgent`**: Show pulse animation and color on workspaces with urgent windows. Set to `true` to enable.

### Window Title

Shows the title of the currently focused window.

```toml
[widgets.window_title]
icon = true
truncation = true
truncation_size = 50
tooltip = true
mappings = true
title_map = []
fallback = "class" # "class" | "title"
fallback_icon = "󰣆" # Glyph for the fallback title; "" drops it
```

- **`title_map`**: List of mapping rules to rename window titles.
- **`fallback`**: What to show when no title is available.
- **`fallback_icon`**: Glyph prefixed to the fallback title, used when no
  `title_map` rule matches. Defaults to a window glyph; set it to `""` to show the
  bare title. Note that `icon = false` only drops the glyph from `title_map`
  matches, not from the fallback.

### Window Count

Shows the number of windows in the current workspace.

```toml
[widgets.window_count]
label_format = " [{count}]"
hide_when_zero = true
tooltip = true
```

Variables available in `label_format`: `{count}`.

### Overview Button

Button that opens the window overview/exposé.

```toml
[widgets.overview_button]
label_format = ""
tooltip = true
```

### Taskbar

Shows running applications as clickable icons similar to a traditional taskbar.

```toml
[widgets.taskbar]
icon_size = 22
ignored = []
tooltip = true
show_current_workspace_only = false
hide_special_workspace_apps = false
```

---

## Date, Time & Calendar

### Date & Time Menu

Shows the current date/time with a calendar popover and event notifications.

```toml
[widgets.date_time]
date_format = " %a %b %d,"
label_format = "{datetime}"
calendar = true
clock_format = "12h" # "12h" | "24h"
dropdown_show_seconds = false # Show seconds in the dropdown clock
hover_reveal = false
reveal_duration = 500

[widgets.date_time.notification]
enabled = true
count = true
hide_count_on_zero = true
```

Variables available in `label_format`: `{icon}` (the notification glyph) and `{datetime}` (the live date/time from `date_format`). The notification icon stays outside the label unless `label_format` places it with `{icon}`; `hover_reveal` hides only the date text behind the revealer.

### World Clock

Shows time in multiple timezones.

```toml
[widgets.world_clock]
use_24hr = true
label_format = "󱉊"
timezones = ["America/New_York", "Asia/Tokyo"]
```

---

## Media & Audio Widgets

### MPRIS Media Controls

Displays currently playing media with playback controls.

```toml
[widgets.mpris]
truncation_size = 20
tooltip = true
label_format = "{title} - {artist}"
hide_when_no_player = true
ignore = []
player_priority = ["spotify", "firefox*"]
```

Variables available in `label_format`: `{title}`, `{artist}`, `{album}`, `{name}`.

`player_priority` is an ordered list of glob patterns matched against player names; the first match wins, and players matching no pattern come last.

Requires `playerctl`. Automatically hides when no media player is running.

### Cava Audio Visualizer

Real-time audio visualization powered by Cava.

```toml
[widgets.cava]
bars = 10
color = "#89b4fa"
```

Requires Cava to be installed and configured.

---

## System Utilities

### Screenshot

Capture screenshots with annotation support.

```toml
[widgets.screenshot]
path = "Pictures/Screenshots"
label_format = ""
tooltip = true
annotation = true
delayed = false
delayed_timeout = 5000
capture_sound = false
```

Uses `grimblast` for captures and `satty` for annotations.

### Screen Recording

Start/stop screen recording with optional audio.

```toml
[widgets.recorder]
path = "Videos/Screencasting"
tooltip = true
audio = true
delayed = false
delayed_timeout = 5000
```

Uses `wf-recorder` for recording.

### OCR (Optical Character Recognition)

Extract text from a screen region using Tesseract.

```toml
[widgets.ocr]
tooltip = true
label_format = ""
quiet = false
```

Supports the `{lang}` field, which renders the active tesseract language (e.g. `eng`).

Requires `tesseract`, `slurp`, and `imagemagick`.

### Clipboard Manager

Clipboard history manager with image support.

```toml
[widgets.clipboard]
label_format = ""
tooltip = true
item_tooltip = false
show_images = true
enable_pinning = true
```

Uses `cliphist` for clipboard history.

### USB Manager

Manage USB drive mounting and ejection.

```toml
[widgets.usb_manager]
label_format = ""
tooltip = true
min_size_gb = 2 # ignore smaller filesystems; 0 disables the filter
ignored_filesystems = ["swap", "vfat", "iso9660", "squashfs"]
ignored_labels = ["system reserved", "recovery", "winre tools", "efi", "esp"]
```

Supports the `{count}` field, which renders the number of mounted USB partitions.
It stays empty until the popover has been opened once, since that is when the
device scan runs.

---

## Input & Language Widgets

### Keyboard Layout

Displays the current keyboard layout.

```toml
[widgets.keyboard]
tooltip = true
label_format = "󰌌 {layout}"
language_name_map = { "English (US)" = "EN", "Czech (QWERTY)" = "Czech" }
```

- **`language_name_map`**: Overrides the displayed name for a layout, keyed by the raw name Hyprland reports. Unmapped layouts keep the built-in short name.
- **`{layout}`**: The active layout name.
- **`{caps_state}`**, **`{num_state}`**: Caps Lock and Num Lock state as `on` or `off`.

### Language

Shows the current input language.

```toml
[widgets.language]
tooltip = true
truncation_size = 2
label_format = ""
```

### Submap

Displays the active Hyprland keybind submap.

```toml
[widgets.submap]
tooltip = true
label_format = "󰌌 {submap}"
hide_on_default = false
```

Hides automatically when the active submap is the default.

---

## UI & Application Widgets

### Launcher Button

Opens the application launcher popup.

```toml
[widgets.launcher_button]
label_format = "󰀻"
tooltip = true
```

### Quick Settings

A comprehensive quick settings panel with user info, controls, and media.

The `toggles` array selects which quick settings buttons appear. Available
toggles: wifi, bluetooth, vpn, power_profiles, hyprsunset, hypridle,
notification, darkmode, flightmode, screenshot, recorder. They flow two per
row; an empty array hides the toggle section entirely. darkmode, flightmode and
vpn are opt-in and not enabled by default. The vpn tile connects the active
NetworkManager VPN/WireGuard profile; its submenu lists every profile so you can
pick one.
Screenshot and recorder are enabled by default and match the standalone
[Screenshot](/en/features/widgets#screenshot) and [Screen
Recording](/en/features/widgets#screen-recording) widgets.

A separate **Displays** row always appears below the sliders; it lists
connected outputs and focuses the one you click.

```toml
[widgets.quick_settings]
wifi_list_height = 200 # height of the Wi-Fi network list viewport
toggles = [
  "wifi",
  "bluetooth",
  # "vpn",
  "power_profiles",
  "hyprsunset",
  "hypridle",
  "notification",
  "recorder",
  "screenshot",
]

[widgets.quick_settings.user]
avatar = "~/.face"
name = "system"
distro_icon = true

[widgets.quick_settings.controls]
sliders = ["brightness", "volume"]

[widgets.quick_settings.media]
enabled = true
ignore = []
truncation_size = 30
show_album = true
show_artist = true
show_player_icon = true
show_time = true
show_time_tooltip = true
# Hide the media section when no player is playing or paused
hide_when_stopped = true
```

### System Tray

System tray for background applications (NetworkManager, Bluetooth, etc.).

```toml
[widgets.system_tray]
icon_size = 16
ignored = []
hidden = []
overrides = {} # glob pattern -> icon name or file path, first match wins
hide_when_empty = false
```

### Wallpaper Button

Opens the wallpaper selection popup. The daemon it applies wallpapers with is set in `[modules.wallpaper]`: `hyprpaper` (default) or `awww` (the renamed swww).

```toml
[widgets.wallpaper]
label_format = ""
tooltip = true

[modules.wallpaper]
backend = "hyprpaper" # or "awww"
directory = "~/Pictures/Wallpapers" # ~ and env vars are expanded
sort = "date" # or "name" (A-Z)
tile_width = 256 # thumbnail width in pixels
tile_height = 144 # thumbnail height in pixels
tile_radius = 10 # thumbnail corner radius
grid_columns = 3 # thumbnails per row
```

### Settings Button

Opens the in-app settings GUI.

```toml
[widgets.settings]
label_format = "󰒓"
tooltip = true
```

### Theme Switcher

Quickly switch between installed themes.

```toml
[widgets.theme_switcher]
label_format = ""
notify = false # Show notification on theme change
```

### Cheatsheet

Displays a searchable keybind cheatsheet for Hyprland.

```toml
[widgets.cheatsheet]
label_format = "󰌌" # the fixed glyph; "" for no label at all
tooltip = true
title = "Hyprland Cheatsheet"
columns = 3
groups_per_page = 6
max_entries_per_group = 8
```

### Emoji Picker

Search and insert emoji characters.

```toml
[widgets.emoji_picker]
label_format = ""
tooltip = true
per_row = 9
per_column = 4
```

### Kanban Board

A simple Kanban task management board.

```toml
[widgets.kanban]
label_format = "󱞁"
tooltip = true
```

### Todoist

A locally saved todo list with unlimited nesting, filters, inline edit,
subtask composing and drag-and-drop reordering.

```toml
[widgets.todoist]
label_format = "󰝖"
tooltip = true
# "active" | "total" | "done" | "hidden"
count_mode = "active"
max_items = 200
max_text_length = 500
```

- **`count_mode`**: What the bar pill shows — active todos, total, done, or nothing.
- **Storage**: Saved to `$XDG_DATA_HOME/tsumiki/todoist.json`. Deleted items stay in the file with a `deletedAt` timestamp and are hidden from the list.
- **`max_items`**: Cap on visible todos (minimum 10).
- **`max_text_length`**: Characters stored per todo (minimum 40).

Drag the handle to reorder: drop in the top or bottom quarter of a row to place the todo before or after it, or in the middle to make it a subtask.

### Pomodoro Timer

A Pomodoro productivity timer.

```toml
[widgets.pomodoro]
label_format = "🍅"
tooltip = true
```

### GitHub Tray

Account-wide GitHub tray: unread notifications, repositories, and per-repository
issues, pull requests and Actions runs — plus desktop alerts for new stars,
followers and workflow results.

Every API call goes through the `gh` CLI, so install and authenticate it first:

```bash
gh auth login
```

```toml
[widgets.github_tray]
label_format = ""
tooltip = true
# Optional login used as a fallback while the gh session user is resolved.
username = ""
# GitHub Enterprise Server host (must be added to gh), empty = github.com
hostname = ""
avatar_size = 44
notifications_per_page = 8 # unread notifications per inbox page
default_tab = "inbox" # "inbox" | "repos"
max_repos = 10
sort_by = "updated" # "updated" | "pushed" | "created" | "stars" | "name"
sort_order = "desc"
own_repos_only = false # only show repos owned by your account (hide org/collaborator)
# Seconds profile and repository data stay cached before a refetch (0 disables).
cache_ttl = 3600
notification_interval = 60 # seconds between unread refreshes
workflow_runs_max = 10
show_notifications = true
# Editor used to open locally-mapped repositories.
local_editor = "code"
# Map owner/repository to a local folder to open it in your editor from the tray.
local_projects = { "owner/repository" = "~/code/repository" }

[widgets.github_tray.notify_reasons]
review_requests = true
mentions = true
assignments = true
pr_comments = true
issue_comments = true

[widgets.github_tray.alerts]
enabled = true
new_stars = true
new_forks = true
new_issues = true
new_followers = true
new_notifications = true
workflow_started = true
workflow_success = true
workflow_failure = true
workflow_cancelled = true
```

### Cloudflare WARP

Manage Cloudflare WARP VPN connection — connect, disconnect, and view status.

```toml
[widgets.cloudflare_warp]
label_format = ""
tooltip = true
connected_icon = ""
disconnected_icon = ""
```

Supports the `{icon}` and `{state}` fields (`"connected"` / `"disconnected"`); the live WARP glyph fills `{icon}` where placed and otherwise leads the label.

- **connected_icon** / **disconnected_icon**: Nerd Font icons shown in the bar for each state.
- Click the widget to open a popover with a toggle button.
- Requires `warp-cli` from [Cloudflare WARP Client for Linux](https://developers.cloudflare.com/warp-client/get-started/linux/).
- The service polls `warp-cli status` every 5 seconds to detect state changes.

### DNS Switcher

Quickly switch between popular DNS providers directly from the bar.

```toml
[widgets.dns_switcher]
label_format = "󰚘"
tooltip = true
```

Supports the `{current_dns}` field, which renders the active provider name (or the default label when DNS is untouched). The glyph is written literally into `label_format`.

Click to open a popover with pre-configured providers:

| Provider   | Primary DNS      | Secondary DNS     |
| ---------- | ---------------- | ----------------- |
| Cloudflare | `1.1.1.1`        | `1.0.0.1`         |
| Google     | `8.8.8.8`        | `8.8.4.4`         |
| OpenDNS    | `208.67.222.222` | `208.67.220.220`  |
| AdGuard    | `94.140.14.14`   | `94.140.15.15`    |
| Quad9      | `9.9.9.9`        | `149.112.112.112` |

Includes a "Reset to Default (ISP)" button to restore automatic DNS.

- Uses `nmcli` (NetworkManager) to manage DNS settings.
- DNS changes require Polkit authentication (`pkexec`).
- The service polls `nmcli` every 3 seconds to detect the current DNS server.

### IP Monitor

Displays the current IP address.

```toml
[widgets.ip_monitor]
label_format = "󰖟"
tooltip = true
```

### Stopwatch

A simple stopwatch/timer.

```toml
[widgets.stopwatch]
stopped_icon = "󱫞"
running_icon = "󱫠"
```

### Click Counter

A counter that increments on each click.

```toml
[widgets.click_counter]
count = 0
```

### Breathe

A breathing exercise guide widget.

```toml
[widgets.breathe]
label_format = ""
tooltip = true
```

### Weather

Displays current weather conditions for a location.

```toml
[widgets.weather]
location = "kathmandu"
label_format = "{temperature} {condition}"
tooltip = true
expanded = true
temperature_unit = "celsius" # "celsius" | "fahrenheit"
wind_speed_unit = "kmh" # "kmh" | "mph" | "ms" | "beaufort"
time_format = "12h" # "12h" | "24h"
interval = 86400
hover_reveal = true
reveal_duration = 500
provider = "open-meteo" # "open-meteo" | "wttr"
```

Variables available in `label_format`: `{icon}`, `{location}`, `{temperature}`, `{condition}`, `{humidity}`, `{wind_speed}`, `{sunrise}`, `{sunset}`.

`hover_reveal` hides the label behind a revealer that slides open on hover. The weather icon stays visible; add `{icon}` to `label_format` to place the glyph in the revealed text instead.

---

## Popover Click Actions

Popover widgets support configurable click actions. Each slot accepts:

- `""` - keep the widget's built-in behavior
- `dropdown:<name>` - toggle the target popover (registered by widget name, same bar/toplevel)

Slots: `left_click`, `right_click`, `middle_click`.

```toml
[widgets.date_time]
left_click = "dropdown:weather" # left click opens weather
right_click = "" # keep calendar toggle
middle_click = "" # no-op

[widgets.weather]
left_click = "dropdown:weather" # default: toggle own popover
```

Conflicted widgets (weather, date_time, system_tray, ip_monitor, ai_usage, github_tray, collapsible groups) keep legacy behavior when a slot is set to `""`. `dropdown:<name>` replaces only that slot.

---

## Layout & Grouping Widgets

### Divider

A visual separator between bar sections.

```toml
[widgets.divider]
size = 2
```

For advanced configuration, see [Advanced Configuration](/en/configuring/advanced) for configuration and usage.
