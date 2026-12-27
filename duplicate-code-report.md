## 4. Code duplication

### 4.1 Near-duplicate toggle-widget UI state machine

- **Location:** `shared/button_toggle.py`
- **Status:** Already partially consolidated into `_StateToggleButton`; remaining duplication should be checked for subclasses after refactors.
- **Recommendation:** Keep only state-source differences in subclasses. Add tests that both subclasses produce identical label/icon/tooltip/cache behavior.

### 4.2 Todo descendant algorithms

- **Location:** `services/todoist.py`
- **Status:** `descendant_ids()` now delegates to `_descendant_ids_within(self.todos, todo_id)`.
- **Finding:** Verify no call path bypasses the shared static closure helper or reimplements parent traversal in workspace/mutation code.

### 4.3 DBus `GetManagedObjects` plumbing

- **Location:** `services/disks.py`
- **Status:** `_MANAGED_OBJECTS_REPLY` and `_managed_objects_async()` centralize repeated call arguments.
- **Remaining risk:** Sync/async result parsing and disk-info caching still duplicate list/build/cache patterns.
- **Recommendation:** Add one `_cache_disk_info()` helper and reuse it in list, get, async insertion, and D-Bus events.

### 4.4 Duplicate weather payload entries

- **Location:** `utils/weather_icons.py`
- **Status:** Exact aliases were removed for known identical payloads.
- **Remaining risk:** Long strings/quotes and mapping fields may still be duplicated by semantic aliases.
- **Finding:** The same thunder quote is duplicated for `386/389` payloads; this may be intentional, but it is data duplication.

### 4.5 Overlapping screen-key maps

- **Location:** `services/screenkey.py`
- **Status:** Letter/digit/symbol tables were consolidated.
- **Remaining risk:** `KEY_MAP` and `CHAR_MAP` still use intentionally overlapping uppercase/symbol definitions; keep shared constants and test all key maps as a table.

### 4.6 Weather/recorder/microphone fade loops

- **Location:** multiple widgets as listed above
- **Finding:** These loops share the same structure: capture start time, compute normalized progress, set opacity, return `True` until complete.
- **Recommendation:** Extract a shared `fade_widget(widget, duration_ms, frame_ms, on_complete=None)` helper under `shared/` and track its source in teardown.

### 4.7 Row label construction

- **Locations:** `modules/launcher.py`, `widgets/clipboard.py`, and several submenu/list modules
- **Finding:** Icons, title labels, subtitle labels, ellipsis settings, and container boxes are built separately with similar code.
- **Recommendation:** Keep a small shared list-row component rather than a broad framework abstraction.

### 4.8 List/row wrapper constructor boilerplate

- **Locations:** `shared/list.py`, `shared/listboxrow.py`, `shared/circle_image.py`, `shared/lottie.py`, `shared/sinewave_slider.py`
- **Finding:** Similar Fabric/Widget constructor forwarding and `Gtk.DrawingArea` setup remain.
- **Recommendation:** Extract only genuinely shared constructor defaults/helper functions. Do not hide all widget-specific behavior in a large base class.

### 4.9 Test setup duplication

- **Locations:** `tests/test_plugin_manager.py`, `tests/test_network.py`, `tests/test_vpn_service.py`, `tests/test_github_tray.py`, `tests/test_dock_comprehensive.py`
- **Finding:** Mock GTK/services and fixture setup repeat across test classes.
- **Recommendation:** Add table-driven helpers/fixtures for common cases, especially launcher row and signal-service mocks.
