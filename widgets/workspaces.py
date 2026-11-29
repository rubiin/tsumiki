from fabric.core.widgets import WorkspaceButton
from fabric.hyprland.service import HyprlandEvent
from fabric.hyprland.widgets import HyprlandWorkspaces

from shared.widget_container import BoxWidget
from utils.functions import get_defaults, unique_list
from utils.hyprland import hyprland_service
from utils.widget_utils import setup_cursor_hover

_WORKSPACES_DEFAULTS = get_defaults("widgets.workspaces", {})


def _event_workspace_id(event: HyprlandEvent) -> int | None:
    """Numeric id from a v2 payload; scratchpads put an address there."""
    try:
        return int(event.data[0])
    except (IndexError, TypeError, ValueError):
        return None


class WorkSpacesWidget(BoxWidget):
    """A widget to display the current workspaces."""

    def __init__(self, **kwargs):
        super().__init__(name="workspaces", spacing=1, **kwargs)

        self.ignored_ws = {
            int(x)
            for x in unique_list(
                self.config.get("ignored", _WORKSPACES_DEFAULTS["ignored"])
            )
        }
        self.icon_map = self.config.get("icon_map", _WORKSPACES_DEFAULTS["icon_map"])
        self.label_format = self.config.get(
            "label_format", _WORKSPACES_DEFAULTS["label_format"]
        )
        self.workspace_count = self.config.get("count", _WORKSPACES_DEFAULTS["count"])
        self.hide_unoccupied = self.config.get(
            "hide_unoccupied", _WORKSPACES_DEFAULTS["hide_unoccupied"]
        )
        self.show_special = self.config.get(
            "show_special", _WORKSPACES_DEFAULTS["show_special"]
        )
        self.show_urgent = self.config.get(
            "show_urgent", _WORKSPACES_DEFAULTS["show_urgent"]
        )
        self.style = self.config.get("style", _WORKSPACES_DEFAULTS["style"])

        # Create a HyperlandWorkspace widget to manage workspace buttons
        self.children = _HyprlandWorkspaces(
            show_urgent=self.show_urgent,
            name="workspaces_widget",
            style_classes=self.style,
            spacing=4,
            # Create buttons for each workspace if occupied
            buttons=self._filter_workspaces(),
            # Factory function to create buttons for each workspace
            buttons_factory=self._setup_button,
            invert_scroll=self.config.get(
                "reverse_scroll", _WORKSPACES_DEFAULTS["reverse_scroll"]
            ),
            empty_scroll=self.config.get(
                "empty_scroll", _WORKSPACES_DEFAULTS["empty_scroll"]
            ),
        )

    def _create_workspace_label(self, ws_id: int) -> str:
        return self.icon_map.get(str(ws_id), self.label_format.format(id=ws_id))

    def _button_visible(self, button: WorkspaceButton) -> bool:
        """Whether a workspace button belongs on the bar right now.

        ``hide_unoccupied`` reads the button's ``empty`` flag. Fabric flips that
        flag in ``workspace_created``/``workspace_destroyed`` but only toggles
        the ``empty`` style class, so an empty workspace kept a visible bubble.
        """
        if button.id in self.ignored_ws or not (self.show_special or button.id >= 0):
            return False
        return not (self.hide_unoccupied and button.empty)

    def _setup_button(self, ws_id: int) -> WorkspaceButton:
        button = WorkspaceButton(
            id=ws_id,
            v_align="center",
            label=self._create_workspace_label(ws_id) if self.style != "pill" else None,
            visible=False,
        )

        # A baked button starts empty, and nothing else re-evaluates visibility
        # when occupancy changes, so the widget owns it from here on.
        button.connect(
            "notify::empty",
            lambda *_: button.set_visible(self._button_visible(button)),
        )
        button.set_visible(self._button_visible(button))

        setup_cursor_hover(button)  # fix this , do not use this

        return button

    def _filter_workspaces(self):
        """Filter workspaces based on occupancy."""
        if self.hide_unoccupied:
            return None
        else:
            return [
                self._setup_button(ws_id)
                for ws_id in range(1, self.workspace_count + 1)
                if ws_id not in self.ignored_ws
            ]


# TODO: remove this override once Hyprland 0.57+ is fully supported on fabric
class _HyprlandWorkspaces(HyprlandWorkspaces):
    """Gates urgent handling on config; tolerates id-less special workspaces."""

    def __init__(self, show_urgent: bool = False, **kwargs):
        self._show_urgent = show_urgent
        super().__init__(**kwargs)

    def on_ready(self, *_):
        # Fabric indexes workspace["id"], which Hyprland 0.57 drops for scratchpads.
        hyprland_service.get_workspaces_async(self._on_workspaces_fetched)

    def _on_workspaces_fetched(self, workspaces):
        hyprland_service.get_active_workspace_async(
            lambda active: self._sync_workspaces(workspaces, active)
        )

    def _sync_workspaces(self, workspaces, active_workspace):
        active_id = (active_workspace or {}).get("id")
        for workspace in workspaces or []:
            ws_id = workspace.get("id")
            if ws_id is None:
                continue
            self.workspace_created(ws_id)
            if ws_id == active_id:
                self.workspace_activated(ws_id)

    def on_create_workspace(self, _, event: HyprlandEvent):
        if len(event.data) != 2 or (ws_id := _event_workspace_id(event)) is None:
            return
        return self.workspace_created(ws_id)

    def on_destroy_workspace(self, _, event: HyprlandEvent):
        if len(event.data) != 2 or (ws_id := _event_workspace_id(event)) is None:
            return
        return self.workspace_destroyed(ws_id)

    def on_urgent(self, _, event: HyprlandEvent):
        if not self._show_urgent:
            return
        return super().on_urgent(_, event)
