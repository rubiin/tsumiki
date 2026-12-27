# Architecture Deepening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Deepen four real seams: widget reference resolution, weather forecast projection, notification replacement state, and launcher plugin query lifecycle.

**Architecture:** Keep existing public widget and UI modules as adapters. Put resolution rules, forecast projection, replacement identity, and plugin query cancellation behind small modules or methods with testable interfaces.

**Tech Stack:** Python 3.12, Fabric GTK3, unittest, Ruff, prek.

**Spec:** Architecture report `/tmp/opencode/architecture-review-20261227-232848.html` and user decisions in this session.

## Global Constraints

- Widget references resolve string IDs first, including all-digit IDs, then numeric indices.
- The forecast grid displays the next four upcoming **Forecast Entry** records at the forecast location’s local time, starting after the current hour; stop at local midnight.
- **Replacement** notifications preserve target history ID and position; the daemon ID does not replace history identity.
- **Plugin Query** work cancels on normal-search transitions and retains latest-result generation checks.
- No public config schema or TOML shape changes.
- Keep GTK updates on the GTK main loop.
- Add table-driven or regression tests for production behavior.

## Review Focus

- All-digit IDs must resolve by ID before numeric index.
- Forecast selection must handle timezone offsets, noon, midnight, provider granularity, and fewer than four remaining entries.
- Replacement updates must preserve target ID and position for replaces-id and sync-hint paths.
- Ordinary launcher search must cancel pending and active plugin work.
- Runtime and validation must agree for all indexed collection types.

---

### Task 1: Widget Reference Resolution

**Files:**

- Modify: `utils/validation.py`
- Modify: `utils/widget_factory.py`
- Test: `tests/test_validation.py`
- Test: `tests/test_widget_factory.py`

- [ ] **Step 1: Write failing table tests** for all-digit ID precedence and runtime/validation agreement across group, collapsible, and custom_widget.
- [ ] **Step 2: Run focused tests and verify they fail.**
- [ ] **Step 3: Add one shared indexed-reference resolver module function used by validation and runtime.** ID lookup first, numeric fallback second.
- [ ] **Step 4: Keep validation and runtime diagnostics local while returning the same resolved index or resolution failure.**
- [ ] **Step 5: Run focused tests and verify pass.**

### Task 2: Weather Forecast Projection

**Files:**

- Modify: `widgets/weather.py`
- Modify: `services/weather.py`
- Test: `tests/test_weather_service.py`
- Test: `tests/test_weather_widget.py`

- [ ] **Step 1: Add failing table tests** for next-hour selection, location-local midnight, provider entries, and four-to-fewer entries.
- [ ] **Step 2: Run focused tests and verify they fail.**
- [ ] **Step 3: Add forecast projection in `services/weather.py` or a narrow shared weather module** that combines time, weather code, and temperature before rendering.
- [ ] **Step 4: Update `WeatherMenu` to render projected entries and no longer index temperatures separately.**
- [ ] **Step 5: Run focused tests and verify pass.**

### Task 3: Notification Replacement State

**Files:**

- Modify: `services/custom_notification.py`
- Modify: `modules/notification.py`
- Modify: `widgets/datetime_menu.py`
- Test: `tests/test_notification_service.py`
- Test: `tests/test_notification_module.py`
- Test: relevant datetime-menu tests

- [ ] **Step 1: Add failing replacement tests** proving replaces-id and sync-hint updates preserve target ID and list position across history and date menu.
- [ ] **Step 2: Run focused tests and verify they fail.**
- [ ] **Step 3: Deepen notification replacement resolution in `custom_notification.py`; popup and date menu consume the same resolved target.**
- [ ] **Step 4: Preserve existing DND, persistence, throttling, animation, and popup lifetime distinctions.**
- [ ] **Step 5: Run focused tests and verify pass.**

### Task 4: Launcher Plugin Query Lifecycle

**Files:**

- Modify: `modules/launcher.py`
- Test: `tests/test_launcher_help.py`
- Test: `tests/test_plugin_manager.py` if plugin cancellation behavior needs it

- [ ] **Step 1: Add failing tests** for ordinary-search cancellation and stale pending/active plugin work.
- [ ] **Step 2: Run focused tests and verify they fail.**
- [ ] **Step 3: Add a narrow plugin query lifecycle method in `Launcher`** that owns timer cancellation, active worker cancellation, generation increment, and latest-result rendering checks.
- [ ] **Step 4: Call it when entering ordinary search and preserve close behavior.**
- [ ] **Step 5: Run focused tests and verify pass.**
