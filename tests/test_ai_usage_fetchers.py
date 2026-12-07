import json
import os
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from services.ai_usage import (
    _copilot_token,
    _exec_shell_stdout,
    _secret_tool,
    fetch_antigravity,
    fetch_claude,
    fetch_codex,
    fetch_copilot,
    fetch_deepseek,
    fetch_grok,
    fetch_kimi,
    fetch_mistral,
    fetch_opencode,
    fetch_openrouter,
    fetch_zai,
)

SECRET = "super-secret-value"


def response(payload, status=200):
    return status, payload


class FetcherTest(unittest.TestCase):
    """Provider HTTP and local credential tests."""

    def test_claude_oauth_request_and_error(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": directory}, clear=False),
        ):
            credentials = Path(directory) / ".credentials.json"
            credentials.write_text(
                json.dumps({"claudeAiOauth": {"accessToken": SECRET}})
            )
            payload = {"five_hour": {"utilization": 20, "resets_at": 1_700_000_000}}
            with mock.patch(
                "services.ai_usage.request_json", return_value=response(payload)
            ) as request:
                result = fetch_claude()
            url = request.call_args.args[0]
            headers = request.call_args.args[1]
            self.assertEqual(url, "https://api.anthropic.com/api/oauth/usage")
            self.assertEqual(headers["Authorization"], f"Bearer {SECRET}")
            self.assertEqual(headers["anthropic-beta"], "oauth-2025-04-20")
            self.assertEqual(result.entries[0].percent_used, 20)

            with mock.patch(
                "services.ai_usage.request_json", return_value=response(None, 401)
            ):
                failed = fetch_claude()
            self.assertNotIn(SECRET, failed.error)
            self.assertEqual(failed.reason, "auth_expired")

    def test_codex_auth_request(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.dict(os.environ, {"CODEX_HOME": directory}, clear=False),
        ):
            (Path(directory) / "auth.json").write_text(
                json.dumps({"tokens": {"access_token": SECRET, "account_id": "acct"}})
            )
            payload = {"rate_limit": {"primary_window": {"used_percent": 30}}}
            with mock.patch(
                "services.ai_usage.request_json", return_value=response(payload)
            ) as request:
                result = fetch_codex()
            self.assertEqual(result.entries[0].percent_used, 30)
            self.assertEqual(
                request.call_args.args[0], "https://chatgpt.com/backend-api/wham/usage"
            )
            headers = request.call_args.args[1]
            self.assertEqual(headers["Authorization"], f"Bearer {SECRET}")
            self.assertEqual(headers["ChatGPT-Account-Id"], "acct")

    def test_copilot_token_and_headers(self):
        payload = {
            "quota_snapshots": {
                "premium_interactions": {"entitlement": 10, "remaining": 5}
            }
        }
        with mock.patch.dict(os.environ, {"COPILOT_GITHUB_TOKEN": SECRET}, clear=False):  # noqa: SIM117
            with mock.patch(
                "services.ai_usage.request_json", return_value=response(payload)
            ) as request:
                result = fetch_copilot()
        self.assertEqual(result.entries[0].percent_used, 50)
        self.assertEqual(
            request.call_args.args[0], "https://api.github.com/copilot_internal/user"
        )
        headers = request.call_args.args[1]
        self.assertEqual(headers["Authorization"], f"token {SECRET}")
        self.assertEqual(headers["X-GitHub-Api-Version"], "2025-04-01")

    def test_opencode_key_and_windows(self):
        payload = {"usage": {"rolling": {"percent": 15, "resetsAt": 1_700_000_000}}}
        with mock.patch.dict(os.environ, {"OPENCODE_GO_API_KEY": SECRET}, clear=False):  # noqa: SIM117
            with mock.patch(
                "services.ai_usage.request_json", return_value=response(payload)
            ) as request:
                result = fetch_opencode()
        self.assertEqual(result.entries[0].name, "Rolling")
        self.assertEqual(
            request.call_args.args[0], "https://opencode.ai/zen/go/v1/usage"
        )
        self.assertEqual(request.call_args.args[1]["Authorization"], f"Bearer {SECRET}")

    def test_zai_key_host_and_limits(self):
        payload = {"success": True, "code": 200, "data": {"limits": []}}
        with mock.patch.dict(os.environ, {"ZAI_API_KEY": SECRET}, clear=False):  # noqa: SIM117
            with mock.patch(
                "services.ai_usage.request_json", return_value=response(payload)
            ) as request:
                result = fetch_zai()
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(
            request.call_args.args[0], "https://api.z.ai/api/monitor/usage/quota/limit"
        )
        self.assertEqual(request.call_args.args[1]["Authorization"], f"Bearer {SECRET}")
        kwargs = request.call_args.kwargs
        self.assertEqual(
            kwargs["headers"]["Accept-Language"], "en-US,en"
        ) if "headers" in kwargs else None

    def test_kimi_key_base_and_usage(self):
        payload = {"usages": {"limit_5h": {"used_ratio": 0.5}}}
        with mock.patch.dict(os.environ, {"KIMI_API_KEY": SECRET}, clear=False):  # noqa: SIM117
            with mock.patch(
                "services.ai_usage.request_json", return_value=response(payload)
            ) as request:
                result = fetch_kimi()
        self.assertEqual(result.entries[0].percent_used, 50)
        self.assertEqual(
            request.call_args.args[0], "https://api.kimi.com/coding/v1/usages"
        )
        self.assertEqual(request.call_args.args[1]["Authorization"], f"Bearer {SECRET}")
        self.assertEqual(request.call_args.args[1]["User-Agent"], "dms-ai-quotas")

    def test_deepseek_missing_key_and_rate_limit(self):
        env = {"DEEPSEEK_API_KEY": "", "AIQ_VAULT_DEEPSEEK": ""}
        with mock.patch.dict(os.environ, env, clear=False):
            result = fetch_deepseek()
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(result.reason, "not_authenticated")

        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": SECRET}, clear=False):  # noqa: SIM117
            with mock.patch(
                "services.ai_usage.request_json", return_value=response(None, 429)
            ):
                failed = fetch_deepseek()
        self.assertEqual(failed.reason, "rate_limited")
        self.assertNotIn(SECRET, failed.error)

    def test_openrouter_credits(self):
        payload = {"data": {"total_credits": 10, "total_usage": 4}}
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": SECRET}, clear=False):  # noqa: SIM117
            with mock.patch(
                "services.ai_usage.request_json", return_value=response(payload)
            ) as request:
                result = fetch_openrouter()
        self.assertEqual(
            request.call_args.args[0], "https://openrouter.ai/api/v1/credits"
        )
        self.assertEqual(result.balances[0].total, 6)

    def test_mistral_budget_and_subscription(self):
        budget = {"api_budget": {"initial_budget": 10, "usage_percentage": 25}}
        subscription = {"plan_name": "INDIVIDUAL"}
        with mock.patch.dict(os.environ, {"MISTRAL_API_KEY": SECRET}, clear=False):  # noqa: SIM117
            with mock.patch(
                "services.ai_usage.request_json",
                side_effect=[response(budget), response(subscription)],
            ) as request:
                result = fetch_mistral()
        self.assertEqual(request.call_count, 2)
        self.assertEqual(
            request.call_args_list[0].args[0],
            "https://api.mistral.ai/v1/billing/budget",
        )
        self.assertEqual(
            request.call_args_list[1].args[0],
            "https://api.mistral.ai/v1/billing/subscription",
        )
        self.assertEqual(result.plan, "Pro")

    def test_grok_local_auth(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.dict(os.environ, {"GROK_HOME": directory}, clear=False),
        ):
            (Path(directory) / "auth.json").write_text(
                json.dumps({"session": {"key": SECRET, "email": "x@example.com"}})
            )
            payload = {"config": {"creditUsagePercent": 33}}
            with mock.patch(
                "services.ai_usage.request_json", return_value=response(payload)
            ) as request:
                result = fetch_grok()
        self.assertEqual(result.entries[0].percent_used, 33)
        self.assertEqual(
            request.call_args.args[0],
            "https://cli-chat-proxy.grok.com/v1/billing?format=credits",
        )
        self.assertEqual(request.call_args.args[1]["Authorization"], f"Bearer {SECRET}")

    def test_antigravity_native_snapshot_without_credentials(self):
        native = {
            "captured_at": 1_700_000_000,
            "plan": "Pro",
            "buckets": [
                {
                    "bucketId": "gemini-5h",
                    "remainingFraction": 0.25,
                    "resetAt": 1_700_000_000,
                }
            ],
        }
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.dict(
                os.environ,
                {"ANTIGRAVITY_USAGE_FILE": directory + "/native.json"},
                clear=False,
            ),
        ):
            Path(directory, "native.json").write_text(json.dumps(native))
            with mock.patch("services.ai_usage._antigravity_token", return_value=None):
                result = fetch_antigravity()
        self.assertEqual(result.status, "ok")
        self.assertEqual(
            result.source if hasattr(result, "source") else result.extra.get("source"),
            "native",
        )
        self.assertEqual(result.entries[0].percent_used, 75)


class ShellHelperTest(unittest.TestCase):
    """Credential lookups use `exec_shell_command`."""

    def test_secret_tool_uses_exec_shell_command_with_quoted_args(self):
        args = ("lookup", "service name", "user")
        with (
            mock.patch(
                "services.ai_usage.shutil.which", return_value="/bin/secret-tool"
            ),
            mock.patch(
                "services.ai_usage.exec_shell_command", return_value=SECRET
            ) as exec_command,
        ):
            self.assertEqual(SECRET, _secret_tool(*args))

        shell_command = exec_command.call_args.args[0]
        shell_parts = shlex.split(shell_command)
        self.assertEqual(["sh", "-c"], shell_parts[:2])
        quoted_command = shlex.join(["secret-tool", *args])
        self.assertIn(f"output=$({quoted_command} 2>/dev/null)", shell_parts[2])

    def test_secret_tool_returns_empty_on_failure(self):
        with (
            mock.patch(
                "services.ai_usage.shutil.which", return_value="/bin/secret-tool"
            ),
            mock.patch("services.ai_usage.exec_shell_command", return_value=False),
        ):
            self.assertEqual("", _secret_tool("lookup"))

    def test_copilot_token_uses_exec_shell_command(self):
        with (
            mock.patch("services.ai_usage._env", return_value=""),
            mock.patch("services.ai_usage.shutil.which", return_value="/bin/gh"),
            mock.patch(
                "services.ai_usage.exec_shell_command", return_value=SECRET
            ) as exec_command,
        ):
            self.assertEqual(SECRET, _copilot_token())

        shell_command = exec_command.call_args.args[0]
        script = shlex.split(shell_command)[2]
        self.assertIn("output=$(gh auth token 2>/dev/null)", script)


class ExecShellStdoutTest(unittest.TestCase):
    """Shell output is returned only after a successful exit."""

    def test_returns_output_only_when_command_succeeds(self):
        successful = shlex.join(["sh", "-c", "printf hello; printf err >&2"])
        failed = shlex.join(["sh", "-c", "printf hello; printf err >&2; exit 3"])
        failed_stdout = shlex.join(["sh", "-c", "printf hello; exit 3"])
        self.assertEqual("hello", _exec_shell_stdout(successful))
        self.assertEqual("", _exec_shell_stdout(failed))
        self.assertEqual("", _exec_shell_stdout(failed_stdout))


if __name__ == "__main__":
    unittest.main()
