# GTK3 UX Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remediate duplicate-code-report sections 2.2 through 2.8 with lifecycle-safe GTK3 patterns.

**Architecture:** Keep GTK3 APIs. Add small shared GTK3 helpers for accessibility and focus-out semantics, centralize launcher row keyboard state, preserve style-only reload behavior, and leave widget trees intact during theme changes.

**Tech Stack:** Python 3.12, Fabric GTK3, unittest, Ruff, SCSS/Sass

**Spec:** `duplicate-code-report.md`

## Global Constraints

- Use GTK3 APIs only; do not add GTK4/libadwaita APIs.
- Keep the public configuration schema and TOML shape unchanged unless a test proves a needed switch.
- Own timers and signal handlers through `TeardownMixin` where widgets inherit it.
- Preserve launcher behavior: Tab/Shift+Tab autocomplete, Ctrl+Space complete, arrows move selection, Enter activate, Escape close.
- Theme-only reload must reapply CSS without rebuilding stateful widget trees.
- No broad rewrite of all legacy event signals; consolidate only duplicate semantics named in 2.2 and 2.8.

## Review Focus

- Focus moving from one control inside a popover to another must not close it.
- Rapid popover reopen/close must not let a stale focus-out callback hide the new instance.
- Arrow navigation must update both visual selection and accessible row state.
- Icon-only controls and sliders must expose meaningful GTK names/labels.
- Styling-only config changes must not restart Tsumiki or recreate widget trees.

---

### Task 1: Add shared GTK3 accessibility helpers

**Files:**

- Modify: `shared/widget_container.py`
- Modify: `shared/buttons.py`
- Modify: `shared/setting_scale.py`
- Modify: `shared/list.py`
- Test: `tests/test_accessibility_helpers.py`

**Interfaces:**

- Consumes: GTK3 `Gtk.Widget` methods.
- Produces: `set_widget_accessible_name(widget, name)`, `set_widget_accessible_description(widget, description)` in `shared/widget_container.py`.
- Produces: `SubmenuRowMixin.set_row_active(active, label=None)` updating CSS and `set_tooltip_text`/accessible name/description.

- [ ] **Step 1: Write failing tests**

Create tests with mocked widgets that assert the helpers call `set_can_focus`, `set_name` or tooltip/name APIs and that `SubmenuRowMixin.set_row_active` updates accessible state text.

- [ ] **Step 2: Run the test and verify it fails**

Run: `uv run python -m unittest tests.test_accessibility_helpers -v`
Expected: FAIL with missing helper imports or behavior.

- [ ] **Step 3: Implement shared helpers**

Add small helper functions to `shared/widget_container.py` and use them in `HoverButton`, `SettingSlider.icon_button`, `SettingSlider.scale`, and `SubmenuRowMixin` for stable names and dynamic active descriptions.

- [ ] **Step 4: Run the test and verify it passes**

Run: `uv run python -m unittest tests.test_accessibility_helpers -v`
Expected: PASS.

### Task 2: Implement launcher selected-row accessibility and approved keyboard behavior

**Files:**

- Modify: `modules/launcher.py`
- Test: `tests/test_launcher_accessibility.py`

**Interfaces:**

- Consumes: `_app_rows`, `_plugin_rows`, `_app_selected`, `_plugin_selected`, `search_entry`.
- Produces: `_set_app_selection(index)`, `_set_plugin_selection(index)`, and `_update_row_accessible_state(row, label, selected)` helpers.

- [ ] **Step 1: Write failing tests**

Add table-driven tests for:

- Tab and Shift+Tab autocomplete.
- Ctrl+Space autocomplete/completion.
- Arrow keys and Enter preserve app/plugin selection behavior.
- Moving selection marks exactly one row selected and exposes `selected` in its accessible name/tooltip.
- Escape closes and restores predictable entry focus.

- [ ] **Step 2: Run the tests and verify they fail**

Run: `uv run python -m unittest tests.test_launcher_accessibility -v`
Expected: FAIL for missing helper methods or Ctrl+Space handling.

- [ ] **Step 3: Implement launcher row state**

Set launcher result buttons `set_can_focus(False)` because row selection is controlled by the search entry. Keep the entry as the sole text-navigation focus. Add accessible labels with app/command title and selected state; update labels on selection changes. Add explicit Ctrl+Space handling to the existing Tab completion path.

- [ ] **Step 4: Run the tests and verify they pass**

Run: `uv run python -m unittest tests.test_launcher_accessibility -v`
Expected: PASS.

### Task 3: Fix popover focus-out ownership and internal focus transitions

**Files:**

- Modify: `shared/popover.py`
- Test: `tests/test_popover_focus.py`

**Interfaces:**

- Consumes: `_content_window`, `_visible`, `_suppress_focus_out`, `_schedule_timeout`, `_cancel_timeout`.
- Produces: `_focus_still_inside_popover() -> bool` and `_hide_after_focus_out() -> bool` that only closes after focus is outside the shell.

- [ ] **Step 1: Write failing tests**

Test internal focus event, external focus event, suppression, and rapid reopen. Mock `Gtk.Window.get_focus` or equivalent available API and assert no close timer is armed for internal focus and stale timers are cancelled after reopen/hide.

- [ ] **Step 2: Run the tests and verify they fail**

Run: `uv run python -m unittest tests.test_popover_focus -v`
Expected: FAIL for missing internal-focus check or stale-timer behavior.

- [ ] **Step 3: Implement popover focus-out fix**

On focus-out, check the window's current focus descendant; if focus remains in `_shell`/`_content` or `_suppress_focus_out` is set, cancel/skip close. When external focus loss remains, schedule the keyed close timer with replacement and teardown ownership already provided by `TeardownMixin`. Recheck outside focus before hiding.

- [ ] **Step 4: Run the tests and verify they pass**

Run: `uv run python -m unittest tests.test_popover_focus -v`
Expected: PASS.

### Task 4: Consolidate GTK3 event handling for named legacy widgets

**Files:**

- Create: `shared/gtk_events.py`
- Modify: `widgets/system_tray.py`
- Modify: `widgets/ocr.py`
- Modify: `widgets/todoist.py`
- Modify: `modules/polkit.py`
- Test: `tests/test_gtk_events.py`

**Interfaces:**

- Produces: `connect_key_activate(widget, callback)`, `connect_button_activate(widget, callback)`, `is_primary_press(event)`, `is_escape(event)` in `shared/gtk_events.py`.
- Uses GTK3 signal names only (`key-press-event`, `button-press-event`).

- [ ] **Step 1: Write failing tests**

Add tests proving Enter/Space are handled consistently, Escape closes an entry, and only primary pointer presses activate controls.

- [ ] **Step 2: Run the test and verify it fails**

Run: `uv run python -m unittest tests.test_gtk_events -v`
Expected: FAIL with missing module/helper exports.

- [ ] **Step 3: Implement shared GTK3 event helper**

Create a small helper module and route the listed widgets through it where duplicate semantics exist. Preserve existing widget-specific behavior and lifecycle teardown for handlers.

- [ ] **Step 4: Run the test and verify it passes**

Run: `uv run python -m unittest tests.test_gtk_events -v`
Expected: PASS.

### Task 5: Verify and tighten theme reload separation

**Files:**

- Modify: `utils/config_watcher.py` if needed
- Modify: `services/style.py` if needed
- Test: `tests/test_config_watcher.py`
- Test: `tests/test_style_service.py`

**Interfaces:**

- Produces: no API change.
- Preserves: `_styling_only_change(data)`, `_apply_styling(styling)`, `StyleService.reload_from_config()`.

- [ ] **Step 1: Add or update failing tests**

Add assertions that styling-only changes call style reload, do not schedule bar restart, and do not invoke widget reconstruction. Add CSS apply test that retains Application widget tree/focus state.

- [ ] **Step 2: Run tests and verify failures**

Run: `uv run python -m unittest tests.test_config_watcher tests.test_style_service -v`
Expected: existing implementation may pass; if no failure, document verification only.

- [ ] **Step 3: Tighten implementation only if tests expose a gap**

Keep `_apply_styling` separate from `_restart_tsumiki`; add no widget rebuild signal. Avoid edits if style-only behavior is already isolated.

- [ ] **Step 4: Run tests and verify pass**

Run: `uv run python -m unittest tests.test_config_watcher tests.test_style_service -v`
Expected: PASS.

### Task 6: Verify the combined remediation

**Files:**

- Modify: `duplicate-code-report.md` status notes only if requested
- Test: all touched test modules

- [ ] **Step 1: Run Ruff**

Run: `uv run ruff check .`
Expected: PASS.

- [ ] **Step 2: Run the full suite**

Run: `uv run python -m unittest discover tests -q`
Expected: 2252 or more tests pass.

- [ ] **Step 3: Compile SCSS**

Run: `sass styles/main.scss ~/tmp/style.css --no-source-map`
Expected: PASS because no SCSS is intentionally changed unless focus CSS is added and verified.

- [ ] **Step 4: Run pre-commit hooks**

Run: `prek run --all-files`
Expected: PASS.

- [ ] **Step 5: Re-read the diff**

Review changed files for lifecycle leaks, stale callbacks, broad rewrites, and config/schema drift.
