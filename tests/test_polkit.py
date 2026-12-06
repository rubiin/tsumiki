"""Tests for the polkit authentication module.

These tests focus on core logic without requiring a running desktop environment.
They cover:
- Helper protocol parsing (text decoding)
- Identity resolution from D-Bus arguments
- Request queue behavior
- Error handling
"""

import unittest
from unittest.mock import MagicMock, patch

from services.polkit_agent import (
    PolkitAgentService,
    PolkitIdentity,
    PolkitRequest,
    parse_identities,
    preferred_identity,
    username_for_uid,
)
from utils.polkit_helper import decode_strescape, parse_helper_line


class TestHelperProtocol(unittest.TestCase):
    """Test parsing of lines from the polkit helper."""

    def test_decode_strescape_newline(self):
        result = decode_strescape("PAM_PROMPT_ECHO_OFF \\t Password:\\r\\n")
        self.assertIn("Password:", result)
        self.assertNotIn("\\n", result)

    def test_decode_strescape_octal_and_escaped_chars(self):
        # \n -> newline byte; \' -> single quote; \" -> quote; \\ -> backslash
        result = decode_strescape(r"a\n b' c\" d\\e")
        self.assertIn("\n", result)
        self.assertIn("'", result)
        self.assertIn('"', result)
        self.assertIn("d\\e", result)

    def test_parse_helper_line_success(self):
        message = parse_helper_line("SUCCESS")
        self.assertEqual(message.kind, "success")
        self.assertEqual(message.text, "")

    def test_parse_helper_line_failure(self):
        message = parse_helper_line("FAILURE")
        self.assertEqual(message.kind, "failure")
        self.assertEqual(message.text, "")

    def test_parse_helper_line_prompt_off(self):
        message = parse_helper_line("PAM_PROMPT_ECHO_OFF Password:")
        self.assertEqual(message.kind, "prompt")
        self.assertEqual(message.text, "Password:")
        self.assertFalse(message.echo_on)

    def test_parse_helper_line_prompt_on(self):
        message = parse_helper_line("PAM_PROMPT_ECHO_ON Password:")
        self.assertTrue(message.echo_on)

    def test_parse_helper_line_error(self):
        message = parse_helper_line("PAM_ERROR_MSG Invalid password")
        self.assertEqual(message.kind, "error")
        self.assertEqual(message.text, "Invalid password")

    def test_parse_helper_line_info(self):
        message = parse_helper_line("PAM_TEXT_INFO Some info")
        self.assertEqual(message.kind, "info")
        self.assertEqual(message.text, "Some info")

    def test_parse_helper_line_unknown(self):
        message = parse_helper_line("PAM_UNKNOWN_LINE")
        self.assertEqual(message.kind, "unknown")
        self.assertEqual(message.text, "")


class TestUsernameForUid(unittest.TestCase):
    """Test resolving account name for a uid via pwd lookup."""

    def test_resolves_existing_user(self):
        with patch("pwd.getpwuid", return_value=MagicMock(pw_name="testuser")):
            self.assertEqual(username_for_uid(1000), "testuser")

    def test_resolves_nonexistent(self):
        with patch("pwd.getpwuid", side_effect=KeyError):
            self.assertIsNone(username_for_uid(999999999))


class TestParseIdentities(unittest.TestCase):
    """Extract resolvable unix-user identities from raw D-Bus arguments."""

    def test_extract_valid_and_duplicate(self):
        raw = [
            ("unix-user", {"uid": 1000, "details": {"name": "testuser"}}),
            ("unix-user", {"uid": 1001, "details": {"name": "otheruser"}}),
            ("unix-user", {"uid": 1000, "details": {"name": "duplicate"}}),
        ]
        names = {1000: "testuser", 1001: "otheruser"}
        with patch(
            "services.polkit_agent.username_for_uid",
            side_effect=lambda uid: names.get(uid),
        ):
            identities = parse_identities(raw)
        self.assertEqual(len(identities), 2)
        self.assertEqual(identities[0].username, "testuser")
        self.assertEqual(identities[1].username, "otheruser")
        self.assertEqual(identities[0].uid, 1000)
        self.assertEqual(identities[1].uid, 1001)

    def test_ignore_non_unix_user(self):
        self.assertEqual(parse_identities([("nobody", {"uid": 65532})]), [])

    def test_ignore_invalid_details_type(self):
        self.assertEqual(parse_identities([("unix-user", "not-a-dict")]), [])

    def test_ignore_unknown_uid(self):
        with patch("services.polkit_agent.username_for_uid", return_value=None):
            self.assertEqual(parse_identities([("unix-user", {"uid": 42})]), [])


class TestPreferredIdentity(unittest.TestCase):
    """Prefer the agent's own account matching its uid."""

    def test_prefer_own_uid(self):
        identities = [
            PolkitIdentity(username="user1", uid=1000),
            PolkitIdentity(username="user2", uid=1001),
        ]
        with patch("services.polkit_agent.os.getuid", return_value=1001):
            result = preferred_identity(identities)
        self.assertIsNotNone(result)
        self.assertEqual(result.username, "user2")
        self.assertEqual(result.uid, 1001)


class TestPolkitRequest(unittest.TestCase):
    """Test PolkitRequest data construction."""

    def test_request_fields(self):
        identities = [PolkitIdentity(username="user", uid=1000)]
        request = PolkitRequest(
            cookie="cookie",
            action_id="action-id",
            message="Enter password",
            icon_name="dialog-password",
            details={"polkit.action": "login"},
            identities=identities,
            selected=identities[0],
        )
        self.assertEqual(request.cookie, "cookie")
        self.assertEqual(request.action_id, "action-id")
        self.assertEqual(request.message, "Enter password")
        self.assertEqual(request.icon_name, "dialog-password")
        self.assertEqual(request.details["polkit.action"], "login")
        self.assertEqual(request.selected.username, "user")
        self.assertEqual(request.selected.uid, 1000)
        self.assertEqual(request.failures, 0)
        self.assertEqual(request.error, "")


class _FakeSession:
    """Stand-in for PolkitHelperSession that never touches the real helper."""

    def __init__(self, *args, **kwargs):
        self.cancelled = False

    def run(self):
        result = MagicMock(success=False, message="Authentication failed.")
        return result

    def cancel(self):
        self.cancelled = True


class TestPolkitAgentServiceQueue(unittest.TestCase):
    """Test the service request queue and cancellation."""

    def setUp(self):
        self.service = PolkitAgentService()
        self.service._requests = []
        self.service._current = None
        self.service._session = None
        self.service._generation = 0
        self.service._worker = None
        self.service._registered = False
        self.service._fallback_registered = False

    def _add_request(self, cookie="test-cookie"):
        with patch("services.polkit_agent.username_for_uid", return_value="user"):
            return self.service._begin_authentication(
                action_id="test-action",
                message="msg",
                icon_name="icon",
                details={},
                cookie=cookie,
                raw_identities=[("unix-user", {"uid": 1000})],
            )

    def test_queue_advance_empty(self):
        self.service._advance()
        self.assertIsNone(self.service.current_request)

    def test_current_request_after_add(self):
        self._add_request()
        self.assertIsNotNone(self.service.current_request)
        self.assertEqual(self.service.current_request.action_id, "test-action")
        self.assertEqual(self.service.current_request.cookie, "test-cookie")

    def test_submit_password_starts_session(self):
        self._add_request()
        with patch("services.polkit_agent.PolkitHelperSession", _FakeSession):
            started = self.service.submit_password("any")
        self.assertTrue(started)
        self.assertIsNotNone(self.service._session)

    def test_submit_password_returns_false_when_busy(self):
        self._add_request()
        with patch("services.polkit_agent.PolkitHelperSession", _FakeSession):
            self.assertTrue(self.service.submit_password("any"))
            self.assertFalse(self.service.submit_password("any"))

    def test_submit_password_requires_current(self):
        with patch("services.polkit_agent.PolkitHelperSession", _FakeSession):
            self.assertFalse(self.service.submit_password("any"))

    def test_cancel_current(self):
        self._add_request()
        with patch("services.polkit_agent.PolkitHelperSession", _FakeSession):
            self.service.submit_password("any")
        self.service.cancel_current()
        self.assertIsNone(self.service.current_request)
        self.assertIsNone(self.service._session)

    def test_cancel_cookie_removes_request(self):
        self._add_request(cookie="c1")
        self._add_request(cookie="c2")
        self.service._cancel_cookie("c1")
        self.assertIsNotNone(self.service.current_request)
        self.assertEqual(self.service.current_request.cookie, "c2")
        self.assertEqual(len(self.service._requests), 0)

    def test_begin_authentication_no_identities(self):
        result = self.service._begin_authentication(
            action_id="a",
            message="m",
            icon_name="i",
            details={},
            cookie="c",
            raw_identities=[],
        )
        self.assertIsNotNone(result)
        self.assertIsNone(self.service.current_request)

    def test_registration_changes(self):
        self.assertFalse(self.service.registered)
        with (
            patch("services.polkit_agent.Gio.bus_get_sync", return_value=MagicMock()),
            patch.object(self.service, "_call_register", return_value=True),
        ):
            ok = self.service.register()
        self.assertTrue(ok)
        self.assertTrue(self.service.registered)


if __name__ == "__main__":
    unittest.main()
