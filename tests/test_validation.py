"""Tests for utils/validation.py — schema and widget validation utilities."""

import json
import os
import tempfile
import unittest
from typing import ClassVar
from unittest import mock

from utils.validation import (
    _format_allowed_values,
    _format_config_value,
    _get_config_collection,
    _get_named_format_keys,
    _has_named_custom_widget,
    _load_schema,
    _resolve_schema_ref,
    _schema_type_matches,
    _validate_indexed_reference,
    _validate_schema_enums,
    validate_config_enums,
    validate_format_strings,
    validate_widget_reference,
    validate_widgets,
    warn_deprecated_keys,
)
from utils.widget_factory import IndexedWidgetHelper


class ResolveSchemaRefTest(unittest.TestCase):
    """Test _resolve_schema_ref with local JSON schema references."""

    def test_resolves_local_ref(self):
        root = {"definitions": {"Foo": {"type": "string"}}}
        node = {"$ref": "#/definitions/Foo"}
        self.assertEqual(_resolve_schema_ref(node, root), {"type": "string"})

    def test_no_ref_returns_node_unchanged(self):
        node = {"type": "integer"}
        self.assertIs(_resolve_schema_ref(node, {}), node)

    def test_non_string_ref_returns_node(self):
        node = {"$ref": 42}
        self.assertIs(_resolve_schema_ref(node, {}), node)

    def test_external_ref_not_resolved(self):
        node = {"$ref": "http://example.com/schema.json"}
        self.assertIs(_resolve_schema_ref(node, {}), node)

    def test_broken_ref_returns_node(self):
        node = {"$ref": "#/missing/path"}
        self.assertIs(_resolve_schema_ref(node, {"other": 1}), node)

    def test_chained_refs(self):
        root = {"a": {"$ref": "#/b"}, "b": {"type": "boolean"}}
        node = {"$ref": "#/a"}
        self.assertEqual(_resolve_schema_ref(node, root), {"type": "boolean"})


class SchemaTypeMatchesTest(unittest.TestCase):
    """Test _schema_type_matches type comparison logic."""

    def test_none_schema_accepts_any(self):
        self.assertTrue(_schema_type_matches("anything", None))

    def test_string_matches_string(self):
        self.assertTrue(_schema_type_matches("hello", "string"))

    def test_int_matches_integer(self):
        self.assertTrue(_schema_type_matches(42, "integer"))

    def test_int_matches_number(self):
        self.assertTrue(_schema_type_matches(42, "number"))

    def test_float_matches_number(self):
        self.assertTrue(_schema_type_matches(3.14, "number"))

    def test_float_does_not_match_integer(self):
        self.assertFalse(_schema_type_matches(3.14, "integer"))

    def test_bool_matches_boolean(self):
        self.assertTrue(_schema_type_matches(True, "boolean"))

    def test_bool_does_not_match_string(self):
        self.assertFalse(_schema_type_matches(True, "string"))

    def test_none_matches_null(self):
        self.assertTrue(_schema_type_matches(None, "null"))

    def test_dict_matches_object(self):
        self.assertTrue(_schema_type_matches({"a": 1}, "object"))

    def test_list_matches_array(self):
        self.assertTrue(_schema_type_matches([1, 2], "array"))

    def test_union_type(self):
        self.assertTrue(_schema_type_matches("hi", ["string", "null"]))
        self.assertTrue(_schema_type_matches(None, ["string", "null"]))
        self.assertFalse(_schema_type_matches(42, ["string", "null"]))


class FormattingHelpersTest(unittest.TestCase):
    """Test _format_config_value and _format_allowed_values helpers."""

    def test_format_config_value_contains_repr(self):
        result = _format_config_value("bad")
        self.assertIn("'bad'", result)

    def test_format_allowed_values_lists_items(self):
        result = _format_allowed_values(["a", "b"])
        self.assertIn("'a'", result)
        self.assertIn("'b'", result)


class ValidateSchemaEnumsTest(unittest.TestCase):
    """Test _validate_schema_enums with enum, pattern, anyOf, oneOf, nesting."""

    def test_no_schema_dict_passes(self):
        _validate_schema_enums("val", "not-a-dict", {}, "p")

    def test_enum_valid(self):
        schema = {"type": "string", "enum": ["a", "b"]}
        _validate_schema_enums("a", schema, schema, "p")

    def test_enum_invalid(self):
        schema = {"type": "string", "enum": ["a", "b"]}
        with self.assertRaises(ValueError):
            _validate_schema_enums("c", schema, schema, "p")

    def test_pattern_valid(self):
        schema = {"type": "string", "pattern": "^\\d{4}$"}
        _validate_schema_enums("2024", schema, schema, "p")

    def test_pattern_invalid(self):
        schema = {"type": "string", "pattern": "^\\d{4}$"}
        with self.assertRaises(ValueError):
            _validate_schema_enums("abc", schema, schema, "p")

    def test_any_of_first_match_passes(self):
        schema = {
            "anyOf": [
                {"type": "string", "enum": ["x"]},
                {"type": "string", "enum": ["y"]},
            ]
        }
        _validate_schema_enums("x", schema, schema, "p")
        _validate_schema_enums("y", schema, schema, "p")

    def test_any_of_no_match_raises(self):
        schema = {
            "anyOf": [
                {"type": "string", "enum": ["x"]},
                {"type": "string", "enum": ["y"]},
            ]
        }
        with self.assertRaises(ValueError):
            _validate_schema_enums("z", schema, schema, "p")

    def test_one_of_exact_match(self):
        schema = {
            "oneOf": [
                {"type": "string", "enum": ["a"]},
                {"type": "string", "enum": ["b"]},
            ]
        }
        _validate_schema_enums("a", schema, schema, "p")

    def test_one_of_no_match_raises(self):
        schema = {
            "oneOf": [
                {"type": "string", "enum": ["a"]},
                {"type": "string", "enum": ["b"]},
            ]
        }
        with self.assertRaises(ValueError):
            _validate_schema_enums("c", schema, schema, "p")

    def test_type_mismatch_skips_enum_check(self):
        schema = {"type": "string", "enum": ["a"]}
        _validate_schema_enums(42, schema, schema, "p")

    def test_nested_object_validates_children(self):
        schema = {
            "type": "object",
            "properties": {"color": {"type": "string", "enum": ["red", "blue"]}},
        }
        _validate_schema_enums({"color": "red"}, schema, schema, "p")

    def test_nested_object_child_invalid(self):
        schema = {
            "type": "object",
            "properties": {"color": {"type": "string", "enum": ["red", "blue"]}},
        }
        with self.assertRaises(ValueError):
            _validate_schema_enums({"color": "green"}, schema, schema, "p")

    def test_array_items_validated(self):
        schema = {
            "type": "array",
            "items": {"type": "string", "enum": ["x", "y"]},
        }
        _validate_schema_enums(["x", "y"], schema, schema, "p")

    def test_array_items_invalid(self):
        schema = {
            "type": "array",
            "items": {"type": "string", "enum": ["x", "y"]},
        }
        with self.assertRaises(ValueError):
            _validate_schema_enums(["x", "z"], schema, schema, "p")

    def test_tuple_items_validated(self):
        schema = {
            "type": "array",
            "items": [
                {"type": "string", "enum": ["a"]},
                {"type": "integer"},
            ],
        }
        _validate_schema_enums(["a", 1], schema, schema, "p")

    def test_tuple_items_out_of_range_ignored(self):
        schema = {
            "type": "array",
            "items": [{"type": "string", "enum": ["a"]}],
        }
        _validate_schema_enums(["a", "extra"], schema, schema, "p")

    def test_additional_properties_validated(self):
        schema = {
            "type": "object",
            "properties": {"known": {"type": "string"}},
            "additionalProperties": {"type": "integer"},
        }
        _validate_schema_enums({"known": "ok", "extra": 5}, schema, schema, "p")

    def test_additional_properties_invalid_enum(self):
        schema = {
            "type": "object",
            "properties": {"known": {"type": "string"}},
            "additionalProperties": {
                "type": "string",
                "enum": ["a", "b"],
            },
        }
        with self.assertRaises(ValueError):
            _validate_schema_enums({"known": "ok", "extra": "c"}, schema, schema, "p")

    def test_ref_is_resolved(self):
        root = {
            "defs": {"Color": {"type": "string", "enum": ["r", "g", "b"]}},
        }
        schema = {"$ref": "#/defs/Color"}
        _validate_schema_enums("r", schema, root, "p")
        with self.assertRaises(ValueError):
            _validate_schema_enums("x", schema, root, "p")


class GetConfigCollectionTest(unittest.TestCase):
    """Test _get_config_collection dispatcher for different widget types."""

    def test_group(self):
        data = {"widget_groups": [{"id": "g1"}]}
        self.assertEqual(_get_config_collection(data, "group"), [{"id": "g1"}])

    def test_collapsible(self):
        data = {"collapsible_groups": [{"id": "c1"}]}
        result = _get_config_collection(data, "collapsible")
        self.assertEqual(result, [{"id": "c1"}])

    def test_custom_widget(self):
        data = {"widgets": {"custom_widget": [{"id": "w1"}]}}
        result = _get_config_collection(data, "custom_widget")
        self.assertEqual(result, [{"id": "w1"}])

    def test_unknown_type_returns_empty(self):
        self.assertEqual(_get_config_collection({}, "unknown"), [])


class ValidateIndexedReferenceTest(unittest.TestCase):
    """Test _validate_indexed_reference with numeric and string IDs."""

    def test_valid_numeric_index(self):
        collection = ["a", "b", "c"]
        result = _validate_indexed_reference("1", collection, "widget group", "layout")
        self.assertEqual(result, 1)

    def test_out_of_range_index(self):
        collection = ["a", "b"]
        with self.assertRaisesRegex(ValueError, "out of range"):
            _validate_indexed_reference("5", collection, "widget group", "layout")

    def test_non_list_collection(self):
        with self.assertRaisesRegex(ValueError, "must be an array"):
            _validate_indexed_reference("0", "not-a-list", "widget group", "layout")

    def test_string_id_collapsible_group(self):
        collection = [{"id": "tools"}, {"id": "utils"}]
        result = _validate_indexed_reference(
            "tools", collection, "collapsible group", "layout"
        )
        self.assertEqual(result, 0)

    def test_string_id_widget_group(self):
        collection = [{"id": "work"}]
        result = _validate_indexed_reference(
            "work", collection, "widget group", "layout"
        )
        self.assertEqual(result, 0)

    def test_all_digit_ids_resolve_before_numeric_indices_for_every_type(self):
        cases = (
            ("group", "widget group", [{"id": "1"}, {"id": "other"}]),
            ("collapsible", "collapsible group", [{"id": "1"}, {"id": "other"}]),
            ("custom_widget", "custom widget", [{"id": "1"}, {"id": "other"}]),
        )
        for widget_type, collection_name, collection in cases:
            with self.subTest(widget_type=widget_type):
                validation_index = _validate_indexed_reference(
                    "1", collection, collection_name, "layout"
                )
                runtime_index = IndexedWidgetHelper.validate_and_get_index(
                    "1", collection, collection_name
                )
                self.assertEqual(validation_index, 0)
                self.assertEqual(runtime_index, validation_index)

    def test_string_id_not_found(self):
        collection = [{"id": "a"}]
        with self.assertRaisesRegex(ValueError, "No.*with id.*found"):
            _validate_indexed_reference(
                "missing", collection, "collapsible group", "layout"
            )

    def test_string_id_unsupported_type(self):
        with self.assertRaisesRegex(ValueError, "Must be a number"):
            _validate_indexed_reference("abc", ["x"], "other type", "layout")


class HasNamedCustomWidgetTest(unittest.TestCase):
    """Test _has_named_custom_widget detection across config shapes."""

    def test_not_custom_prefix(self):
        self.assertFalse(_has_named_custom_widget("battery", {}))

    def test_shape1_direct_dict(self):
        data = {"widgets": {"custom/hello": {"exec": "echo hi"}}}
        self.assertTrue(_has_named_custom_widget("custom/hello", data))

    def test_shape1_missing(self):
        data = {"widgets": {}}
        self.assertFalse(_has_named_custom_widget("custom/hello", data))

    def test_shape2_custom_widget_dict(self):
        data = {"widgets": {"custom_widget": {"hello": {"exec": "echo"}}}}
        self.assertTrue(_has_named_custom_widget("custom/hello", data))

    def test_shape3_custom_widget_list(self):
        data = {"widgets": {"custom_widget": [{"name": "hello"}]}}
        self.assertTrue(_has_named_custom_widget("custom/hello", data))

    def test_shape3_no_match(self):
        data = {"widgets": {"custom_widget": [{"name": "other"}]}}
        self.assertFalse(_has_named_custom_widget("custom/hello", data))

    def test_widgets_not_dict(self):
        data = {"widgets": "bad"}
        self.assertFalse(_has_named_custom_widget("custom/x", data))


class ValidateWidgetReferenceTest(unittest.TestCase):
    """Test validate_widget_reference dispatcher for regular and special refs."""

    DEFAULT: ClassVar[dict] = {"widgets": {"battery": {}, "volume": {}}}

    def test_valid_regular_widget(self):
        validate_widget_reference("battery", {}, self.DEFAULT, "layout")

    def test_invalid_regular_widget(self):
        with self.assertRaisesRegex(ValueError, "Invalid widget"):
            validate_widget_reference("nonexistent", {}, self.DEFAULT, "layout")

    def test_valid_special_numeric(self):
        data = {"widget_groups": [{"widgets": []}]}
        validate_widget_reference("@group:0", data, self.DEFAULT, "layout")

    def test_valid_special_string_id(self):
        data = {"widget_groups": [{"id": "main", "widgets": []}]}
        validate_widget_reference("@group:main", data, self.DEFAULT, "layout")

    def test_invalid_special_type(self):
        with self.assertRaisesRegex(ValueError, "Unknown widget type"):
            validate_widget_reference("@bogus:0", {}, self.DEFAULT, "layout")

    def test_invalid_reference_format(self):
        with self.assertRaisesRegex(ValueError, "Invalid reference format"):
            validate_widget_reference("@no_colon", {}, self.DEFAULT, "layout")

    def test_named_custom_widget_valid(self):
        data = {"widgets": {"custom/myapp": {"exec": "echo"}}}
        validate_widget_reference("custom/myapp", data, self.DEFAULT, "layout")


class GetNamedFormatKeysTest(unittest.TestCase):
    """Test _get_named_format_keys extraction from format strings."""

    def test_simple_keys(self):
        result = _get_named_format_keys("{title} - {artist}")
        self.assertEqual(result, {"title", "artist"})

    def test_no_keys(self):
        self.assertEqual(_get_named_format_keys("no keys here"), set())

    def test_repeated_key(self):
        self.assertEqual(_get_named_format_keys("{x}{x}"), {"x"})


class ValidateFormatStringsTest(unittest.TestCase):
    """Test validate_format_strings for widget label format validation."""

    def test_valid_format_no_warning(self):
        validate_format_strings(
            {"widgets": {"mpris": {"label_format": "{title} - {artist}"}}}
        )

    @mock.patch("utils.validation.logger")
    def test_unknown_key_warns(self, mock_logger):
        validate_format_strings(
            {"widgets": {"mpris": {"label_format": "{unknown_key}"}}}
        )
        mock_logger.warning.assert_called()
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("unknown key", msg)

    def test_non_string_format_ignored(self):
        validate_format_strings({"widgets": {"mpris": {"label_format": 42}}})

    @mock.patch("utils.validation.logger")
    def test_collapsible_group_rejects_the_icon_field(self, mock_logger):
        """The toggle glyph is written into the format, so there is no field."""
        validate_format_strings({"collapsible_groups": [{"label_format": "{icon}"}]})
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("collapsible_groups[0].label_format", msg)

    @mock.patch("utils.validation.logger")
    def test_collapsible_group_unknown_field_warns(self, mock_logger):
        validate_format_strings(
            {"collapsible_groups": [{"id": "tools", "label_format": "{label}"}]}
        )
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("collapsible_groups[0].label_format", msg)

    @mock.patch("utils.validation.logger")
    def test_a_non_string_custom_widget_format_is_ignored(self, mock_logger):
        validate_format_strings({"widgets": {"custom_widget": [{"label_format": 42}]}})
        mock_logger.warning.assert_not_called()

    def test_a_custom_widget_accepts_the_value_field(self):
        validate_format_strings(
            {"widgets": {"custom_widget": [{"label_format": "{value}%"}]}}
        )

    @mock.patch("utils.validation.logger")
    def test_a_custom_widget_rejects_another_field(self, mock_logger):
        validate_format_strings(
            {"widgets": {"custom_widget": [{"label_format": "{text}"}]}}
        )
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("widgets.custom_widget[0].label_format", msg)

    @mock.patch("utils.validation.logger")
    def test_a_custom_widget_tooltip_format_is_checked(self, mock_logger):
        validate_format_strings(
            {"widgets": {"custom_widget": [{"tooltip_format": "{icon}"}]}}
        )
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("widgets.custom_widget[0].tooltip_format", msg)

    @mock.patch("utils.validation.logger")
    def test_a_custom_widget_named_by_id_is_checked(self, mock_logger):
        validate_format_strings(
            {"widgets": {"custom_widget": {"volume": {"label_format": "{icon}"}}}}
        )
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("widgets.custom_widget.volume.label_format", msg)

    @mock.patch("utils.validation.logger")
    def test_invalid_format_string_warns(self, mock_logger):
        validate_format_strings({"widgets": {"mpris": {"label_format": "{unclosed"}}})
        mock_logger.warning.assert_called()
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("invalid format", msg)

    @mock.patch("utils.validation.logger")
    def test_keyboard_rejects_the_icon_field(self, mock_logger):
        """Its glyph is literal in the format; only ``{layout}`` remains."""
        validate_format_strings({"widgets": {"keyboard": {"label_format": "{icon}"}}})
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("widgets.keyboard.label_format", msg)

    @mock.patch("utils.validation.logger")
    def test_icon_only_widgets_reject_other_fields(self, mock_logger):
        validate_format_strings({"widgets": {"keyboard": {"label_format": "{count}"}}})
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("widgets.keyboard.label_format", msg)

    @mock.patch("utils.validation.logger")
    def test_the_cheatsheet_takes_no_fields(self, mock_logger):
        validate_format_strings(
            {"widgets": {"cheatsheet": {"label_format": "{label}"}}}
        )
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("widgets.cheatsheet.label_format", msg)

    @mock.patch("utils.validation.logger")
    def test_the_icon_gated_widgets_reject_other_fields(self, mock_logger):
        """Every widget that bakes its glyph in accepts no field but its own."""
        for name in (
            "dns_switcher",
            "pomodoro",
            "cloudflare_warp",
            "bluetooth",
            "clipboard",
            "emoji_picker",
            "hypridle",
            "hyprsunset",
            "kanban",
            "overview_button",
            "screenshot",
            "wallpaper",
        ):
            with self.subTest(widget=name):
                validate_format_strings(
                    {"widgets": {name: {"label_format": "{count}"}}}
                )
                msg = mock_logger.warning.call_args[0][0]
                self.assertIn(f"widgets.{name}.label_format", msg)

    @mock.patch("utils.validation.logger")
    def test_the_icon_gated_widgets_reject_the_icon_field(self, mock_logger):
        """An empty valid set still names the offender, so a stale config is caught."""
        for name in ("cheatsheet", "world_clock"):
            with self.subTest(widget=name):
                mock_logger.reset_mock()
                validate_format_strings({"widgets": {name: {"label_format": "{icon}"}}})
                msg = mock_logger.warning.call_args[0][0]
                self.assertIn(f"widgets.{name}.label_format", msg)
                self.assertIn("Valid keys: []", msg)

    @mock.patch("utils.validation.logger")
    def test_the_newly_fielded_widgets_accept_their_own_field(self, mock_logger):
        """theme_switcher, usb_manager and github_tray grew a field."""
        for name, field in (
            ("theme_switcher", "{theme}"),
            ("usb_manager", "{count}"),
            ("github_tray", "{unread}"),
        ):
            with self.subTest(widget=name):
                mock_logger.reset_mock()
                validate_format_strings({"widgets": {name: {"label_format": field}}})
                mock_logger.warning.assert_not_called()

    @mock.patch("utils.validation.logger")
    def test_the_newly_fielded_widgets_reject_the_icon_field(self, mock_logger):
        """``{icon}`` is gone everywhere; these three now name their real key."""
        for name in ("theme_switcher", "usb_manager", "github_tray"):
            with self.subTest(widget=name):
                mock_logger.reset_mock()
                validate_format_strings({"widgets": {name: {"label_format": "{icon}"}}})
                msg = mock_logger.warning.call_args[0][0]
                self.assertIn(f"widgets.{name}.label_format", msg)
                self.assertNotIn("Valid keys: []", msg)

    @mock.patch("utils.validation.logger")
    def test_the_state_widgets_accept_the_state_field(self, mock_logger):
        """Bluetooth, microphone and WARP drive their label through {state}."""
        for name in ("bluetooth", "microphone", "cloudflare_warp"):
            with self.subTest(widget=name):
                mock_logger.reset_mock()
                validate_format_strings(
                    {"widgets": {name: {"label_format": "{state}"}}}
                )
                mock_logger.warning.assert_not_called()

    @mock.patch("utils.validation.logger")
    def test_battery_accepts_the_health_fields(self, mock_logger):
        validate_format_strings(
            {
                "widgets": {
                    "battery": {
                        "label_format": "{percent} {capacity} {temperature} {state}"
                    }
                }
            }
        )
        mock_logger.warning.assert_not_called()

    @mock.patch("utils.validation.logger")
    def test_weather_accepts_every_declared_field(self, mock_logger):
        validate_format_strings(
            {
                "widgets": {
                    "weather": {
                        "label_format": (
                            "{location} {temperature} {condition} {humidity} "
                            "{wind_speed} {sunrise} {sunset}"
                        )
                    }
                }
            }
        )
        mock_logger.warning.assert_not_called()

    @mock.patch("utils.validation.logger")
    def test_dns_and_ocr_accept_their_fields(self, mock_logger):
        validate_format_strings(
            {"widgets": {"dns_switcher": {"label_format": "{current_dns}"}}}
        )
        validate_format_strings({"widgets": {"ocr": {"label_format": "{lang}"}}})
        mock_logger.warning.assert_not_called()


class DeprecationWarningTest(unittest.TestCase):
    """Renamed keys are dropped in silence, so each one must warn.

    ``validate_config_enums`` only walks the properties the schema declares and
    nothing rejects an unknown one, so a config still setting ``label`` or
    ``modules.osd.duration`` loses the setting with no other signal.
    """

    def _warnings(self, parsed: dict) -> list[str]:
        with mock.patch("utils.validation.logger") as mock_logger:
            warn_deprecated_keys(parsed)
            return [call[0][0] for call in mock_logger.warning.call_args_list]

    @mock.patch("utils.validation.logger")
    def test_label_and_label_text_warn(self, mock_logger):
        warn_deprecated_keys({"widgets": {"battery": {"label": True}}})
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("widgets.battery.label", msg)
        self.assertIn("label_format", msg)

        warn_deprecated_keys({"widgets": {"mpris": {"label_text": "Now playing"}}})
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("widgets.mpris.label_text", msg)

    @mock.patch("utils.validation.logger")
    def test_show_icon_warns_again(self, mock_logger):
        """``e0b7806e`` dropped this warning; ``show_icon`` is still unread."""
        warn_deprecated_keys({"widgets": {"cpu": {"show_icon": False}}})
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("widgets.cpu.show_icon", msg)

    @mock.patch("utils.validation.logger")
    def test_collapsible_group_entries_warn(self, mock_logger):
        warn_deprecated_keys(
            {
                "collapsible_groups": [
                    {"icon": "x", "show_icon": False, "label": "Tools"}
                ]
            }
        )
        warnings = [call[0][0] for call in mock_logger.warning.call_args_list]
        self.assertTrue(
            any("collapsible_groups[0].show_icon" in msg for msg in warnings), warnings
        )
        self.assertTrue(
            any("collapsible_groups[0].label" in msg for msg in warnings), warnings
        )

    @mock.patch("utils.validation.logger")
    def test_label_warns_inside_list_entries(self, mock_logger):
        warn_deprecated_keys({"widgets": {"custom_widget": [{"label": "Go"}]}})
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("widgets.custom_widget[0].label", msg)

    @mock.patch("utils.validation.logger")
    def test_moved_cheatsheet_keys_point_at_the_module(self, mock_logger):
        warn_deprecated_keys({"widgets": {"cheatsheet": {"columns": 3}}})
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("widgets.cheatsheet.columns", msg)
        self.assertIn("modules.cheatsheet.columns", msg)

    @mock.patch("utils.validation.logger")
    def test_dropped_cheatsheet_key_says_so(self, mock_logger):
        """``max_entries_per_group`` has no replacement, so name none."""
        warn_deprecated_keys({"widgets": {"cheatsheet": {"max_entries_per_group": 5}}})
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("max_entries_per_group", msg)
        self.assertIn("no replacement", msg)

    @mock.patch("utils.validation.logger")
    def test_renamed_module_keys_warn(self, mock_logger):
        warn_deprecated_keys({"modules": {"osd": {"duration": 2000}}})
        msg = mock_logger.warning.call_args[0][0]
        self.assertIn("modules.osd.duration", msg)
        self.assertIn("modules.osd.timeout", msg)

    @mock.patch("utils.validation.logger")
    def test_osd_style_is_live_again(self, mock_logger):
        """``modules.osd.style`` was restored as a real key, so it must be silent."""
        warn_deprecated_keys({"modules": {"osd": {"style": "compact"}}})

        self.assertEqual([], mock_logger.warning.call_args_list)

    def test_current_config_is_silent(self):
        """The shipped config must not trip its own deprecation warnings."""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name in ("config.toml", "example/config.toml"):
            with self.subTest(config=name):
                import tomllib

                with open(os.path.join(root, name), "rb") as handle:
                    parsed = tomllib.load(handle)
                self.assertEqual([], self._warnings(parsed))

    def test_validate_widgets_runs_the_deprecation_check(self):
        with mock.patch("utils.validation.logger") as mock_logger:
            validate_widgets({"widgets": {"battery": {"label": True}}}, {})
            messages = [call[0][0] for call in mock_logger.warning.call_args_list]
        self.assertTrue(any("widgets.battery.label" in msg for msg in messages))


class ValidateWidgetsTest(unittest.TestCase):
    """Test validate_widgets integration with layout and group validation."""

    DEFAULT: ClassVar[dict] = {"widgets": {"battery": {}, "volume": {}}}

    def test_valid_layout(self):
        parsed = {"layout": {"left_section": ["battery"], "right_section": []}}
        validate_widgets(parsed, self.DEFAULT)

    def test_invalid_widget_in_layout(self):
        parsed = {"layout": {"left_section": ["nonexistent"]}}
        with self.assertRaises(ValueError):
            validate_widgets(parsed, self.DEFAULT)

    def test_valid_group_widgets(self):
        parsed = {
            "layout": {},
            "widget_groups": [{"widgets": ["battery"]}],
        }
        validate_widgets(parsed, self.DEFAULT)

    def test_invalid_group_widget(self):
        parsed = {
            "layout": {},
            "widget_groups": [{"widgets": ["nonexistent"]}],
        }
        with self.assertRaises(ValueError):
            validate_widgets(parsed, self.DEFAULT)


class SingleSourceTest(unittest.TestCase):
    """Validation must live in exactly one place."""

    VALIDATION_NAMES: ClassVar[tuple[str, ...]] = (
        "validate_config_enums",
        "validate_widgets",
        "validate_widget_reference",
        "validate_format_strings",
        "_validate_schema_enums",
        "_validate_indexed_reference",
        "_get_config_collection",
        "_has_named_custom_widget",
        "_get_named_format_keys",
        "_resolve_schema_ref",
        "_schema_type_matches",
    )

    def test_config_uses_this_module(self):
        """The application must validate with the implementation tested here."""
        import utils.config as config

        self.assertIs(config.validate_config_enums, validate_config_enums)
        self.assertIs(config.validate_widgets, validate_widgets)

    def test_functions_module_holds_no_validation(self):
        """``utils.functions`` must not define or re-export validators."""
        import utils.functions as functions

        for name in self.VALIDATION_NAMES:
            self.assertFalse(
                hasattr(functions, name),
                f"utils.functions.{name} duplicates utils.validation.{name}",
            )


class SchemaCacheTest(unittest.TestCase):
    """The schema file is static, so it is parsed at most once per path."""

    _SCHEMA: ClassVar[dict] = {
        "type": "object",
        "properties": {"mode": {"type": "string", "enum": ["dark", "light"]}},
    }

    def setUp(self):
        _load_schema.cache_clear()
        self.addCleanup(_load_schema.cache_clear)

    def _write_schema(self, directory: str) -> str:
        path = os.path.join(directory, "schema.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(self._SCHEMA, handle)
        return path

    def test_schema_is_parsed_once_per_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_schema(tmp)

            with mock.patch("utils.functions.json.load", wraps=json.load) as loader:
                validate_config_enums({"mode": "dark"}, path)
                validate_config_enums({"mode": "light"}, path)

            self.assertEqual(loader.call_count, 1)

    def test_cached_schema_still_rejects_invalid_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_schema(tmp)

            validate_config_enums({"mode": "dark"}, path)

            with self.assertRaisesRegex(ValueError, r"config\.mode"):
                validate_config_enums({"mode": "sepia"}, path)


if __name__ == "__main__":
    unittest.main()
