import fnmatch
import os
import tempfile
import urllib.parse

from fabric.utils import GLib, bulk_connect, idle_add, logger
from fabric.widgets.box import Box

from services.mpris import MprisPlayer, MprisPlayerManager
from shared.media import PlayerBoxStack, css_image_url
from shared.mixins import PopoverMixin
from shared.scrollable_text import ScrollingLabel
from shared.widget_container import ButtonWidget
from utils.colors import Colors
from utils.constants import ASSETS_DIR, NEWLINE_RE
from utils.functions import (
    char_limit_to_px,
    get_defaults,
    get_http_client,
    safe_disconnect,
)
from utils.i18n import _

_MPRIS_DEFAULTS = get_defaults("widgets.mpris", {})


class MprisWidget(ButtonWidget, PopoverMixin):
    """A compact bar widget showing the currently playing track."""

    def __init__(self, **kwargs):
        super().__init__(name="mpris", **kwargs)

        self.player = None
        self._player_update_handlers: list[int] = []
        self._progress_timer_id: int | None = None

        self.default_cover = f"{ASSETS_DIR}/images/disk.png"

        # Scrolling track label
        self.label = ScrollingLabel(
            name="mpris-label",
            style_classes=["panel-text"],
            scroll_on_hover=True,
            max_width=char_limit_to_px(
                self,
                self.config.get("truncation_size", _MPRIS_DEFAULTS["truncation_size"]),
            ),
        )

        # Cover art thumbnail
        self.cover = Box(
            name="mpris-cover",
            style=f"background-image: url('{self.default_cover}');",
        )

        # Progress bar — themed by SCSS (#mpris-progress), sized via the
        # geometry API: a min-width style string would reparse CSS every tick.
        self.progress = Box(name="mpris-progress")
        self.progress_fill = Box(
            name="mpris-progress-fill",
            h_align="start",
        )
        self.progress.children = [self.progress_fill]

        self.meta_box = Box(
            name="mpris-meta-box",
            orientation="v",
            spacing=2,
            h_expand=True,
            v_align="start",
            children=[self.label, self.progress],
        )

        self._last_progress_pct: float | None = None
        self._last_fill_px: int = 0
        self._last_temp_art_path: str | None = None
        self.exit = False
        self._set_default_values()
        self.container_box.children = [self.cover, self.meta_box]

        bulk_connect(
            self,
            {
                "enter-notify-event": self.on_hover_enter,
                "leave-notify-event": self.on_hover_leave,
            },
        )

        self.label_format = self.config.get(
            "label_format", _MPRIS_DEFAULTS["label_format"]
        )

        # Services
        self.mpris_manager = MprisPlayerManager()
        self._register_handlers(
            self.mpris_manager,
            {
                "player-appeared": self.on_player_appeared,
                "player-vanished": self.on_player_vanished,
            },
        )

        for player in self.mpris_manager.players:
            logger.info(
                f"{Colors.INFO}[PLAYER MANAGER] player found: "
                f"{player.get_property('player-name')}",
            )
        player = self._pick_player(self.mpris_manager.players)
        if player is not None:
            self._set_player(player)

        self.setup_popover(
            lambda: PlayerBoxStack(self.mpris_manager, config=self.config),
        )
        # GTK destroys panel widgets from C, so cleanup hangs off the signal.
        self.connect("destroy", self._on_destroy)
        # The 1 Hz progress tick is started/stopped by get_current().

    def _bind_player_updates(self):
        self._unbind_player_updates()
        if self.player is None:
            return

        metadata_signals = [
            "changed",
            "notify::metadata",
            "notify::title",
            "notify::arturl",
            "notify::length",
            "notify::playback-status",
        ]

        for signal_name in metadata_signals:
            self._player_update_handlers.append(
                self.player.connect(signal_name, lambda *_: self.get_current())
            )

    def _sync_progress_timer(self, playback_status):
        """Run the 1 Hz progress tick only while playback actually advances."""
        if playback_status == "playing":
            self._start_progress_timer()
        else:
            self._stop_progress_timer()

    def _start_progress_timer(self):
        if self._progress_timer_id is not None:
            return
        self._progress_timer_id = self._register_repeater(
            GLib.timeout_add(1000, self._on_progress_tick)
        )

    def _stop_progress_timer(self):
        if self._progress_timer_id is None:
            return
        GLib.source_remove(self._progress_timer_id)
        self._unregister_repeater(self._progress_timer_id)
        self._progress_timer_id = None

    def _on_progress_tick(self):
        if self.player and self.player.playback_status == "playing":
            self._update_progress()
        return True

    def _update_progress(self):
        show_progress = False
        self.meta_box.v_align = "start"
        playback_status = self.player.playback_status if self.player else None

        if playback_status not in {"playing", "paused"}:
            self.meta_box.v_align = "center"
            progress_pct = 0.0
        else:
            title = (self.player.title or "").strip()
            show_progress = playback_status in {"playing", "paused"} and bool(title)
            try:
                track_length = (
                    int(self.player.length) if self.player.length is not None else 0
                )
            except (TypeError, ValueError):
                track_length = 0

            try:
                position = (
                    int(self.player.position) if self.player.position is not None else 0
                )
            except (TypeError, ValueError):
                position = 0

            if track_length > 0:
                progress_pct = max(0.0, min(100.0, (position / track_length) * 100.0))
            else:
                progress_pct = 0.0

        self.progress.set_visible(show_progress)

        if not show_progress:
            self._last_progress_pct = None
            self._set_fill_width(0)
            return

        rounded = round(progress_pct, 1)
        if rounded == self._last_progress_pct:
            return

        self._last_progress_pct = rounded
        alloc_width = self.progress.get_allocated_width()
        if alloc_width > 0:
            self._set_fill_width(max(1, round(alloc_width * rounded / 100.0)))
        else:
            self._set_fill_width(0)
            # Not allocated yet: retry on idle, and clear the sentinel.
            self._last_progress_pct = None
            GLib.idle_add(self._update_progress)

    def _set_fill_width(self, fill_px: int):
        """Resize the fill through the geometry API instead of recompiling CSS."""
        if fill_px == self._last_fill_px:
            return
        self._last_fill_px = fill_px
        self.progress_fill.set_size_request(fill_px, -1)

    def _unbind_player_updates(self):
        if self.player is None:
            self._player_update_handlers.clear()
            return

        for handler_id in self._player_update_handlers:
            safe_disconnect(self.player, handler_id)
        self._player_update_handlers.clear()

    def _set_player(self, raw_player):
        self._unbind_player_updates()
        self._last_progress_pct = None
        self.player = MprisPlayer(raw_player)
        self._bind_player_updates()
        self.get_current()

    def _priority_rank(self, player_name: str) -> int:
        """Position of the first matching glob; unmatched players rank last."""
        patterns = self.config.get(
            "player_priority", _MPRIS_DEFAULTS["player_priority"]
        )
        for index, pattern in enumerate(patterns):
            if fnmatch.fnmatch(player_name or "", pattern):
                return index
        return len(patterns)

    def _pick_player(self, players):
        """Pick the highest-priority player, keeping discovery order on ties."""
        ignored = self.config.get("ignore", _MPRIS_DEFAULTS["ignore"])
        candidates = [
            player for player in players if player.props.player_name not in ignored
        ]
        if not candidates:
            return None
        # min() is stable, so equally ranked players keep their order.
        return min(candidates, key=lambda p: self._priority_rank(p.props.player_name))

    def on_player_appeared(self, manager, raw_player):
        if raw_player.props.player_name in self.config.get(
            "ignore", _MPRIS_DEFAULTS["ignore"]
        ):
            return
        if self.player is not None and self.player.playback_status == "playing":
            return
        chosen = self._pick_player(self.mpris_manager.players)
        if chosen is not None:
            self._set_player(chosen)

    def on_player_vanished(self, manager, player_name):
        if self.player is None or self.player.player_name != player_name:
            return
        self._unbind_player_updates()
        self.player = None
        # get_current() below re-syncs the progress tick to whatever it finds.

        fallback = self._pick_player(self.mpris_manager.players)
        if fallback is not None:
            self._set_player(fallback)
            return
        self.get_current()

    def on_hover_enter(self, *_):
        self.label.on_enter_notify()
        return False

    def on_hover_leave(self, *_):
        self.label.on_leave_notify()
        return False

    def _set_artwork(self, art_url):
        if self.exit:
            return
        parsed = urllib.parse.urlparse(art_url)
        if parsed.scheme == "file":
            local_path = urllib.parse.unquote(parsed.path)
            self._update_art(local_path)
        elif parsed.scheme in ("http", "https"):
            GLib.Thread.new("download-artwork", self._download_artwork, art_url)
        else:
            self._update_art(art_url)

    def _download_artwork(self, art_url):
        if self.exit:
            return
        try:
            suffix = urllib.parse.urlparse(art_url).path.rsplit(".", 1)[-1] or ".png"
            response = get_http_client().get(art_url, timeout=5)
            old_temp_path = self._last_temp_art_path
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tf:
                tf.write(response.content)
                local_path = tf.name
            self._last_temp_art_path = local_path
            if (
                old_temp_path
                and old_temp_path != local_path
                and os.path.exists(old_temp_path)
            ):
                try:
                    os.remove(old_temp_path)
                except OSError:
                    logger.debug(f"[Mpris] Failed to remove temp file: {old_temp_path}")
        except Exception:
            local_path = self.default_cover
        idle_add(self._update_art, local_path)

    def _update_art(self, image_path):
        if self.exit:
            if self._last_temp_art_path and os.path.exists(self._last_temp_art_path):
                try:
                    os.remove(self._last_temp_art_path)
                except OSError:
                    logger.debug(
                        f"[Mpris] Failed to remove temp: {self._last_temp_art_path}"
                    )
                self._last_temp_art_path = None
            return
        has_art = bool(image_path) and os.path.isfile(image_path)
        art_path = image_path if has_art else self.default_cover
        self.cover.set_style(f"background-image: url('{css_image_url(art_path)}');")

    def get_current(self):
        if self.exit:
            return
        playback_status = self.player.playback_status if self.player else None
        # A paused player's position never advances, so the tick would be a no-op.
        self._sync_progress_timer(playback_status)
        if playback_status not in {"playing", "paused"}:
            self._set_default_values()
            return

        self.show()
        title = NEWLINE_RE.sub(" ", self.player.title or "").strip()
        bar_label = title or _("widget.mpris.nothing_playing")

        try:
            label_text = self.label_format.format(
                title=title,
                artist=self.player.artist or "",
                album=self.player.album or "",
                name=self.player.player_name or "",
            )
        except (KeyError, ValueError, IndexError):
            label_text = title
        self.label.set_text(label_text)

        art_url = getattr(self.player, "arturl", None) or self.default_cover
        self._set_artwork(art_url)

        self._update_progress()

        self.set_tooltip_if_enabled(bar_label)

    def _set_default_values(self):
        self._last_progress_pct = None
        self.cover.set_style(f"background-image: url('{self.default_cover}');")
        self.label.set_text(_("widget.mpris.nothing_playing"))
        self.meta_box.v_align = "center"
        self.progress.set_visible(False)
        self._set_fill_width(0)
        if self.config.get(
            "hide_when_no_player", _MPRIS_DEFAULTS["hide_when_no_player"]
        ):
            self.hide()

    def _on_destroy(self, *_):
        """Detach from the player and drop the temp download; runs for C destroys."""
        self._stop_progress_timer()
        self._unbind_player_updates()
        self.exit = True
        path, self._last_temp_art_path = self._last_temp_art_path, None
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                logger.debug(f"[Mpris] Failed to remove temp file: {path}")
