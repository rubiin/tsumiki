---
title: Modules Reference
description: Complete documentation for all Tsumiki modules
sidebar:
  order: 2
---

Modules are larger UI surfaces beyond the bar, such as the dock, notifications, overview, and OSD. They are configured under `[modules.<name>]` in `config.toml`.

Unlike widgets, most modules are standalone windows or overlays that need to be explicitly enabled.

---

## Bar

The bar itself is a module. Configures position, layer, auto-hide behavior.

```toml
[modules.bar]
layer = "top" # "top" | "overlay" | "bottom" | "background"
auto_hide = false
auto_hide_timeout = 3000 # milliseconds
location = "top" # "top" | "bottom"
exclusive = true
```

- **`layer`**: Hyprland layer — `top` renders above windows, `background` renders below.
- **`auto_hide`**: Hides the bar after the timeout when not hovered.
- **`location`**: Bar position on screen.
- **`exclusive`**: Reserves screen space for the bar. Set `false` to let windows overlap it, useful with `auto_hide`.

---

## Notification System

Displays desktop notifications as they arrive, with stacking, grouping, and Do Not Disturb.

```toml
[modules.notification]
enabled = true
anchor = "top-right"
layer = "overlay" # "top" | "overlay" | "bottom" | "background"
auto_dismiss = true
respect_expire = true
dnd_on_screencast = true
ignored = []
transition_type = "slide-left" # "slide-left" | "slide-right" | "slide-up" | "slide-down" | "crossfade"
transition_duration = 350
icon_size = 20 # app icon edge length in pixels
per_app_limits = {}
play_sound = false
max_actions = 3
copy_code_action = true
show_timestamp = true
timestamp_format = "relative" # "relative" or strftime format like "%H:%M"
dismiss_on_hover = false
sound_file = "notification4"
max_lines = 4
max_expanded_lines = 20

[modules.notification.timeout]
low = 5000
normal = 10000
critical = 0 # 0 = never expire

[modules.notification.persist]
enabled = true
low = true
normal = true
critical = true
max_count = 200
```

- **`anchor`**: Screen position for the notification window.
- **`layer`**: Hyprland layer for the notification popup.
- **`auto_dismiss`**: Automatically dismiss notifications after their timeout.
- **`respect_expire`**: Whether to respect the expire timeout from the notification sender.
- **`dnd_on_screencast`**: Enables Do Not Disturb mode during screen recording.
- **`per_app_limits`**: Limit notifications per application: `{ "app_name": 5 }`.
- **`copy_code_action`**: Detects one-time (2FA) codes in the body and shows a `Copy "123456"` action that copies the code to the clipboard and dismisses the notification.
- **`show_timestamp`**: Shows a timestamp in the notification header.
- **`timestamp_format`**: `relative` (e.g. `5m ago`) or an absolute `strftime` format like `%H:%M`.
- **`persist`**: Save notifications to disk for recall after restart.

---

## Dock

A pinned-application launcher with intellihide, window previews, and app grouping.

```toml
[modules.dock]
enabled = false
ignored = []
icon_size = 40
behavior = "intellihide" # "intellihide" | "always_show"
tooltip = false
preview_apps = true
preview_size = [200, 130]
layer = "top"
show_when_no_windows = false
group_apps = true
truncation_size = 20
orientation = "horizontal"
bezels = false
bezel_size = 20
always_show_focused = true
hide_special_workspace_apps = false
show_launcher = true
launcher_position = "last" # "first" | "last"
ignored = []
```

- **`bezels`**: Adds curved corners that join the dock to the screen edge (the bottom edge for a horizontal dock, the left edge for a vertical one). The outer margin and the edge-facing corner radius collapse while enabled, so match `bezel_size` to the dock's border radius for a seamless curve.
- **`behavior`**: `intellihide` hides the dock when a window overlaps it; `always_show` keeps it visible.
- **`preview_apps`**: Shows a window preview popup when you hover a dock item.
- **`preview_size`**: Maximum width and height of dock previews in pixels. Defaults to `[200, 130]`.
- **`group_apps`**: Groups multiple windows from the same application.
- **`show_launcher`**: Adds an application launcher icon to the dock.
- **`hide_special_workspace_apps`**: Hides apps on special workspaces (scratchpads).

### Keybindings

Navigate the dock with:

| Action                   | Keybinding                        |
| ------------------------ | --------------------------------- |
| Focus next client        | `Super+Tab`                       |
| Focus previous client    | `Super+Shift+Tab`                 |
| Open launcher            | `Super+Space`                     |
| Move client to workspace | Right-click → "Move to Workspace" |

---

## Overview (Workspace Exposé)

Full-screen overview of all workspaces and their windows.

```toml
[modules.overview]
enabled = false
layer = "top"
anchor = "center"
transition_type = "crossfade" # "crossfade" | "slide-left" | "slide-right" | "slide-up" | "slide-down"
transition_duration = 350
scale = 0.14 # workspace preview scale relative to the monitor
```

Opens with a configurable keybinding (default: `Super+W`). Shows workspace thumbnails with click-to-focus.

---

## Launcher

Keyboard-driven application launcher with search, grid/list layout, and drag-to-pin.

```toml
[modules.launcher]
enabled = false
tooltip = true
icon_size = 32
ignored = []
anchor = "center"
width = 420
height = 620
layout = "list" # "grid" | "list"
grid_columns = 3
grid_spacing = 12
fuzzy_match_threshold = 0.6 # minimum similarity ratio for a fuzzy match (0-1)
min_grid_item_size = 84 # minimum app tile size in grid layout
frequent_limit = 5 # apps in the Frequent section; 0 hides it
pinned_limit = 6 # apps in the Pinned section; 0 hides it
plugins_enabled = true # slash-command plugins (/calc, /translate)
plugins_dir = "" # default: <config>/plugins
plugins = ["calc", "emoji"] # allowlist of plugins to load (empty = none)
```

- **`layout`**: `grid` shows app icons in a grid; `list` shows each app with its
  name and description. The default list view groups results under **Pinned**
  (the launcher's own pinned list, persisted separately from the dock's),
  **Frequent** (apps you launch most) and **All apps**.
- **`anchor`**: Position on screen (`center`, `top`, `bottom`, etc.).
- **`ignored`**: List of desktop file names to exclude from search results.
- **`plugins_enabled`**: Enables slash-command plugins (`/calc`, `/translate`, ...).
- **`plugins_dir`**: Directory containing Python plugins; defaults to `<config>/plugins`.
- **`plugins`**: Strict allowlist of plugin names to load (e.g. `["calc", "emoji"]`).
  An empty list loads **no** plugins — list every plugin you want to use.
  Names are matched case-insensitively against the plugin's `name` (the slash
  command), **not** its aliases.

### Keybindings

| Action        | Keybinding    |
| ------------- | ------------- |
| Open launcher | `Super+Space` |
| Navigate      | Arrow keys    |
| Launch app    | `Enter`       |
| Close         | `Escape`      |

### Slash Commands & Plugins

Type `/` in the search box to browse the available slash commands, or type
`/help` (optionally `/help <filter>`); use one straight away, e.g.
`/calc 2+2` or `/translate bonjour`. Only plugins listed
under `plugins` in `[modules.launcher]` are loaded — an empty list means no
slash commands are available. Plugins are written in Python — drop a `.py`
file (or a package directory) into `plugins/`, add its name to `plugins`,
and restart the bar.

Bundled plugins:

- **`/calc`** — math, units and currency via libqalculate (`qalc`), e.g.
  `/calc 100 cm to inches`.
- **`/translate`** — translation with auto-detected source language, e.g.
  `/translate bonjour`.
- **`/emoji`** — offline emoji search, e.g. `/emoji rocket`.
- **`/clipboard-history`** — search `cliphist` history and copy an item back,
  e.g. `/clipboard-history https://`.
- **`/currency`** — convert between currencies with live rates (Frankfurter,
  no API key), e.g. `/currency 100 usd to eur`.
- **`/kill`** — search running processes and kill the selected one
  (SIGTERM, or SIGKILL with `-9`), e.g. `/kill firefox`. A numeric query is
  treated as a port — `/kill 3000` kills whatever is listening on port 3000.
- **`/port`** — list listening TCP/UDP ports with address, process name and
  PID; optional argument filters results, e.g. `/port 3000`.
- **`/search`** — search the web (DuckDuckGo, no API key) and open a result
  in your browser while copying its URL to the clipboard, e.g.
  `/search fabric hyprland`.
- **`/history`** — search your shell command history (bash, zsh, fish) and
  copy a command back to the clipboard, e.g. `/history git`. Nothing is ever
  executed.
- **`/define`** — look up a word on dict.org's WordNet (DICT protocol, no API
  key), e.g. `/define serendipity`; pick another database with
  `/define -d foldoc monad`.
- **`/shorten`** — shorten a URL via is.gd (TinyURL fallback), e.g.
  `/shorten github.com/rubiin/tsumiki` — Enter copies the short link.
- **`/unicode`** — search and copy Unicode characters by name, e.g.
  `/unicode arrow` or `/unicode copyright`.

Keyboard: `Up`/`Down` move the selection, `Enter` activates the highlighted
row, `Escape` closes.

#### Writing a plugin

Each plugin subclasses `LauncherPlugin`:

```python
# plugins/hello.py
from utils.plugin_manager import LauncherPlugin, PluginResult, copy_to_clipboard


class HelloPlugin(LauncherPlugin):
    name = "hello"  # slash command: /hello
    description = "Say hello"
    icon = "face-smile-symbolic"
    aliases = ["hi"]

    def handle(self, args):
        # Runs on a worker thread - no GTK calls allowed here.
        who = args.strip() or "world"
        return [PluginResult(f"Hello, {who}!", subtitle="Press Enter to copy")]

    def execute(self, result):
        if result:
            copy_to_clipboard(result.title)
        return False  # False closes the launcher
```

- `name` is the slash command; `aliases` registers additional names.
- `handle(args)` returns the rows shown live while you type.
- `execute(result)` runs when a row is activated (Enter/click); return `True`
  to keep the launcher open.
- `handle()` runs on a worker thread — keep it free of GTK calls. Broken
  plugins are skipped with a warning and never crash the bar.
- For multi-file plugins, use a package (a directory with `__init__.py`) and
  re-export the plugin class from `__init__.py`.

For the full plugin API — class attributes, helpers, cancellation,
debouncing, and package layout — see the [Plugin Development guide](/en/resources/plugins).

---

## OSD (On-Screen Display)

Transient overlays for volume, brightness, and other adjustments.

```toml
[modules.osd]
enabled = false
timeout = 1500
anchor = "bottom-center"
layer = "overlay" # "top" | "overlay" | "bottom" | "background"
orientation = "horizontal"
style = "default" # "default" | "compact" | "bar" | "minimal"
percentage = true
icon_size = 28
transition_type = "slide-up" # "slide-up" | "slide-down" | "slide-left" | "slide-right" | "crossfade"
transition_duration = 500
osds = ["brightness", "volume"]
```

- **`osds`**: Which OSD types to show. Available: `brightness`, `volume`, `microphone`, `lockkeys`.
- **`layer`**: Hyprland layer for the OSD window.
- **`percentage`**: Shows a percentage indicator alongside the icon.
- **`style`**: Structural style of the OSD: `default` shows icon, slider and percentage, `compact` drops the slider, `bar` drops the icon, `minimal` removes the box background.

---

## Desktop Clock

A decorative clock overlay on the desktop (layer bottom).

```toml
[modules.desktop_clock]
enabled = false
type = "cookie" # Clock widget type
layer = "bottom"
anchor = "bottom-right"
date_format = "%A, %d %B %Y"
time_format = "%H:%M"
cookie_size = 230
cookie_sides = 9
cookie_dial_style = "dots"
cookie_hour_hand_style = "fill"
cookie_minute_hand_style = "medium"
cookie_second_hand_style = "dot"
cookie_date_style = "bubble"
cookie_show_seconds = false
cookie_show_hour_marks = false
cookie_background_opacity = 1.0
cookie_widget_scale = 1.0
```

The `cookie_*` options configure the visual style of the analog clock widget.

---

## Markets HUD

An optional desktop market overlay showing the configured coin, price, 24-hour
change, sparkline, and total watched-wallet value. Click **Dashboard** to open
the same Market and Wallets dashboard used by the bar widget.

```toml
[modules.markets]
enabled = false
anchor = "bottom-right"
layer = "bottom"
```

- **Disabled by default** (`enabled = false`).
- **`anchor` / `layer`** control only the HUD window placement and stacking.
- HUD width is fixed to **240px** with a **216×42** sparkline.
- The HUD reuses `[widgets.markets]` for ticker/service settings (`widget_coin`,
  `currency`, `interval`, `wallet_interval`, `notify_tx`) and the watchlist state.
- Supported assets (fixed order): **BTC, ETH, SOL, BNB, XRP, DOGE, USDT, USDC**.
- Supported currencies: **USD, CNY, EUR, USDT, USDC**.
- Supported wallet chains: **BTC, ETH, SOL**.
- API sources:
  - CoinGecko `coins/markets` (prices, 24h change, sparkline)
  - CoinGecko `simple/price` (USD/CNY/EUR FX reference)
  - `mempool.space` BTC address API
  - `ethereum-rpc.publicnode.com` ETH JSON-RPC
  - `api.mainnet-beta.solana.com` SOL JSON-RPC
- Wallet handling is **read-only**: no private keys, no signing, no transfers.

---

## Desktop Quotes

Displays rotating inspirational quotes on the desktop.

```toml
[modules.desktop_quotes]
enabled = false
anchor = "bottom-right"
layer = "bottom"
interval = 600 # Seconds between quote rotations
```

Quotes are fetched from an external API.

---

## Desktop Notes

Sticky notes on the desktop. Right-click the desktop and pick **New note** to
add one, drag it by its top strip, type straight into it, and click the dot to
cycle its colour. Notes are saved to `desktop_notes.json` in the Tsumiki data
directory, per monitor, and restored on restart.

```toml
[modules.desktop_notes]
enabled = false
layer = "bottom"
note_width = 240 # Width of each note in pixels
note_height = 180 # Minimum height of the text area in pixels
save_delay = 800 # Milliseconds to wait after an edit before writing to disk
tooltip = true # Show tooltips on note buttons
```

The full-screen window takes mouse clicks for the desktop, so it should stay on
the `bottom` layer; use the close (×) button on a note to delete it. Set
`tooltip = false`, or the global `general.tooltips = false`, to hide the hints
on the note buttons.

---

## Activate Linux

Shows a window activation hint overlay (similar to GNOME's window overview on Alt+Tab).

```toml
[modules.activate_linux]
enabled = false
anchor = "bottom-right"
layer = "bottom"
```

---

## Screen Corners

Adds hot corners to the screen edges.

```toml
[modules.screen_corners]
enabled = false
size = 20
```

---

## Cheatsheet

A searchable Hyprland keybinding cheatsheet.

```toml
[modules.cheatsheet]
enabled = false
columns = 4
groups_per_page = 8
column_width = 300
key_width = 190
column_spacing = 22 # gap between columns in pixels
section_spacing = 2 # gap between sections in pixels
key_spacing = 3 # gap between key badges in pixels
entry_spacing = 8 # gap between keys and description in pixels
accent_keys = ["super"]
```

---

## Screenkey

An always-on-top keystroke and mouse-click visualizer for screencasts, tutorials, and presentations. Shortcuts render as keycaps (for example `Ctrl + C`), with optional typing history, mouse buttons, held-modifier pills, and macOS symbols.

```toml
[modules.screenkey]
enabled = true
visualizer_enabled = true
fade_timeout = 1500 # milliseconds of inactivity before the card clears
layer = "overlay" # background | bottom | top | overlay
anchor = "bottom-center" # center | top | top-left | top-center | top-right | bottom-left | bottom-center | bottom-right
char_limit = 20 # characters kept while typing normally
history_limit = 1 # lines kept on screen (1-5)
custom_separator = "+"
show_shortcuts = true
show_normal_keys = false # privacy mode: keep normal typing hidden
show_mouse_clicks = false
show_modifier_status = false
show_only_modifiers = false
ignore_filter_keys = true # ignore Caps Lock, Num Lock, Scroll Lock
mac_symbols = false
selected_device = "all" # "all" or /dev/input/eventN

[styling.modules.screenkey]
font_size = 24
margin_size = 24
overlay_opacity = 90 # percent
keycap_style = "default" # default | laptop | lowprofile | pbt | minimal
rounded_keycaps = true
```

- **`enabled`**: Creates the overlay window. It stays click-through and transparent until a keystroke arrives.
- **`visualizer_enabled`**: Starts the input listener. Toggle it at runtime with `./tsumiki.sh -ipc toggle screenkey`; the toggle state is saved to `screenkey.json` in the Tsumiki data directory and overrides this option on restart.
- **`show_shortcuts`**: Renders modifier combinations. `show_normal_keys` additionally renders ordinary typing in a rolling buffer.
- **`show_modifier_status`**: Shows a live row of held modifiers; `show_only_modifiers` also renders modifiers pressed on their own.
- **`selected_device`**: `all` monitors every keyboard through `libinput debug-events`; an event path monitors one device through `evtest`.

### Requirements

The visualizer reads input devices directly. On Arch the `libinput` CLI is packaged separately as `libinput-tools`; `evtest` covers a single device and is used automatically when the CLI is absent. Both need permission to read input devices:

```bash
# Arch
sudo pacman -S libinput-tools evtest
sudo usermod -aG input $USER
```

Log out and back in after adding the group. If the tool is missing or the group is not active, Tsumiki logs a warning and shows nothing.

### Keybindings

| Action            | Command                                         |
| ----------------- | ----------------------------------------------- |
| Toggle visualizer | `./tsumiki.sh -ipc toggle screenkey`            |
| Enable on startup | `[modules.screenkey] visualizer_enabled = true` |

---

## Polkit

A native **polkit authentication agent**. When a program requests elevated privileges (e.g. `pkexec`, `systemd`, package managers), Tsumiki shows a centered modal asking for the user password, instead of a separate agent like `polkit-gnome-authentication-agent-1`.

```toml
[modules.polkit]
enabled = false
layer = "overlay" # background | bottom | top | overlay
width = 380 # card width in px
icon_size = 44 # retained for config compatibility; the reference card uses a fixed avatar
show_details = true # retained; the reference layout does not show a details expander
auth_timeout = 90 # seconds per attempt before giving up
```

- **`enabled`**: Registers Tsumiki on the system bus as `org.freedesktop.PolicyKit1.AuthenticationAgent`. **Off by default**, since only one primary agent can own a session.
- **`layer`**: Layer-shell layer for the centered dialog.
- **`auth_timeout`**: Per-attempt timeout; wrong passwords retry in the same dialog.

### Behavior

- Centered modal with identity (avatar + name + host), `Password` field, in-field `→` submit, `Enter unlocks · Esc cancels`.
- **`Enter`** submits; **`Esc`** cancels (`polkit.dismissed`); `CancelAuthentication` kills the active attempt.
- Passwords are passed only to the privileged `/usr/lib/polkit-1/polkit-agent-helper-1`; Tsumiki never calls `AuthenticationAgentResponse` itself.
- Multiple requests are queued FIFO; only resolvable `unix-user` identities are used.

### Requirements

- `polkitd` running on the system bus.
- `/usr/lib/polkit-1/polkit-agent-helper-1` present, **setuid root** or `polkit-agent-helper.socket` active.
- Only one primary agent per session: stop/disable any other agent before enabling this one, e.g. `polkit-gnome-authentication-agent-1`. If another agent is primary, Tsumiki registers as a **fallback** and may not receive requests.

```bash
pkill polkit-gnome-authentication-agent-1 2>/dev/null || true
```

---

## Settings GUI

An in-app GUI for editing Tsumiki configuration.

Triggered from the Settings widget (`[widgets.settings]`). No module-level configuration needed.
