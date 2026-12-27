# Audit Remediation 3-5 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Remediate duplicate-code-report sections 3, 4, and 5.

**Architecture:** Add narrow lifecycle and process seams, consolidate duplicate list-row construction and test fixtures, and add GTK3 accessibility state where practical. Preserve existing public APIs and config shape.

**Tech Stack:** Python 3.12, Fabric GTK3, unittest, Ruff

**Spec:** `duplicate-code-report.md`

## Global Constraints

- Use existing `TeardownMixin` timer and handler ownership.
- Keep GTK3 APIs only.
- Do not change public config schema or TOML shape.
- Keep UI code on the GTK main loop.
- Prefer narrow exception catches over broad handlers only at known boundaries.
- Add table-driven or regression tests for production behavior.

## Review Focus

- Singleton reset hooks must clear test state without recreating production ownership.
- Subprocess and D-Bus callback races must remain lifecycle-safe.
- Shared list-row construction must preserve existing row icons, titles, subtitles, ellipsis, and callbacks.
- Accessibility names must track dynamic active, mute, enabled, and disabled state.
- Focus and contrast styles must remain GTK3-compatible.

---

### Task 1: Lifecycle and maintenance seams

**Files:**

- Modify: `services/__init__.py`
- Modify: selected external-boundary handlers identified from the audit
- Test: `tests/test_service_lifecycle.py`
- Test: relevant existing service tests

**Interfaces:**

- Add explicit singleton reset hooks only where tests already override module globals.
- Preserve existing service instances and signal behavior.

- [ ] Write failing lifecycle tests.
- [ ] Add narrow reset/teardown seam.
- [ ] Run focused tests and Ruff.

### Task 2: Shared list-row and test fixture consolidation

**Files:**

- Modify: `modules/launcher.py`
- Modify: `widgets/clipboard.py`
- Modify: `shared/list.py`
- Modify: representative tests

**Interfaces:**

- Add a small shared list-row constructor helper under `shared/list.py`.
- Keep row-specific callback and layout behavior in callers.

- [ ] Write failing shared-row tests.
- [ ] Implement the minimal helper.
- [ ] Refactor launcher/clipboard call sites.
- [ ] Run focused tests and Ruff.

### Task 3: Dynamic accessibility state and keyboard targets

**Files:**

- Modify: shared and quick-settings controls identified in the audit
- Test: accessibility regression tests

**Interfaces:**

- Update accessible names/tooltips when active, muted, enabled, or disabled state changes.
- Keep existing visual state synchronization.

- [ ] Write failing dynamic-state tests.
- [ ] Apply minimal updates to named controls.
- [ ] Run focused tests and Ruff.

### Task 4: Reduced-motion and focus/high-contrast verification

**Files:**

- Modify: config only if an existing accessibility preference is absent
- Modify: shared animation helpers if needed
- Test: relevant animation/config tests

**Interfaces:**

- Reuse existing transition settings if available.
- Do not add speculative public config switches.

- [ ] Write focused tests for existing transition preference.
- [ ] Apply minimal fallback if a clear gap exists.
- [ ] Run relevant tests.

### Task 5: Full verification and push

- [ ] Run Ruff.
- [ ] Run the full unittest suite.
- [ ] Compile SCSS.
- [ ] Run pre-commit hooks.
- [ ] Review the final diff.
- [ ] Commit and push to master.
