# AI Usage Tracker Design

## Goal

Add `ai_usage`, a native Python Tsumiki widget and service tracking usage percentages and balances for Claude, Codex, GitHub Copilot, OpenCode Go, Z.ai, Kimi, DeepSeek, OpenRouter, Mistral, Grok, and Antigravity.

## Source and scope

Port behavior from `https://github.com/agneswd/dms-ai-quotas`. No bash, `jq`, shell pipeline, or vendored provider scripts. Use existing `httpx`, Python standard library, local CLI logins, environment credentials, and keyring credentials where supported.

Required output for percentage providers is usage percent, not remaining percent. Balance-only providers (DeepSeek, OpenRouter) render balance details; OpenRouter may derive used percent from purchased/used credits when purchased > 0.

## Configuration

```toml
[widgets.ai_usage]
label_format = "AI {worst}"
tooltip = true
refresh_interval = 60
show_reset = true
reset_countdown = false
[widgets.ai_usage.providers]
claude = true
codex = true
copilot = true
opencode = true
zai = true
kimi = true
deepseek = true
openrouter = true
mistral = true
grok = true
antigravity = true
```

`label_format` uses safe named fields. Valid per-provider fields are provider IDs. Each percentage provider value renders `NN%`; unavailable providers render `—`. `{worst}` renders highest percentage across available percentage providers; `{worst_provider}` renders its provider name. Unknown fields render empty. Invalid formatting must not crash the bar. Other repo formatting rules apply.

## Service

```python
ProviderUsage(
    id: str,
    label: str,
    status: str,  # ok | unavailable | error
    reason: str = "",
    error: str = "",
    plan: str | None = None,
    entries: list[UsageEntry] = [],
    balances: list[Balance] = [],
    captured_at: int = 0,
    stale: bool = False,
)
UsageEntry(name: str, percent_used: float, reset_at: int = 0, kind: str = "", details: list[str] = [])
Balance(currency: str, total: float, granted: float = 0, topped_up: float = 0, purchased: float = 0, used: float = 0)
```

Provider IDs and labels match `PROVIDERS`. `percent_used` is clamped 0-100. `reset_at` is epoch seconds. Passed reset windows show 0% used and reset_at=0. Transient network/rate-limit/server errors retain last good data up to 24h marked stale. Provider failures are isolated.

## Providers

1. Claude: local `CLAUDE_CONFIG_DIR` / `~/.claude`, OAuth token, `.claude.json` cache, `GET api.anthropic.com/api/oauth/usage`; session, weekly, scoped weekly windows.
2. Codex: `CODEX_HOME`, `auth.json`, `GET chatgpt.com/backend-api/wham/usage`; 5h, Weekly, Monthly, Code Review, Credits.
3. Copilot: `COPILOT_GITHUB_TOKEN`, `gh auth token`, `GET api.github.com/copilot_internal/user`; Premium Requests, Chat, Completions.
4. OpenCode Go: `OPENCODE_GO_API_KEY` / `OPENCODE_API_KEY`, `OPENCODE_DATA_DIR`, `auth.json`, `opencode.db`, `GET opencode.ai/zen/go/v1/usage`; Rolling, Weekly, Monthly.
5. Z.ai: `ZAI_API_KEY`, `ZAI_API_HOST`, `GET api.z.ai|open.bigmodel.cn/api/monitor/usage/quota/limit`; token/credit/time windows.
6. Kimi: `KIMI_API_KEY`, `KIMI_CODE_HOME`, `KIMI_CODE_BASE_URL`, CLI login, `GET .../usages`; 5h, Weekly, Monthly, Monthly Code and legacy windows.
7. DeepSeek: `DEEPSEEK_API_KEY`, `GET api.deepseek.com/user/balance`; currency balances, granted, top-up, availability in provider data.
8. OpenRouter: `OPENROUTER_API_KEY`, `GET openrouter.ai/api/v1/credits`; purchased, used, remaining.
9. Mistral: `MISTRAL_API_KEY`, `VIBE_HOME`, `GET api.mistral.ai/v1/billing/budget`; API + Vibe monthly budgets, reset, pay-as-you-go, plan.
10. Grok: `GROK_HOME`, local OAuth, `GET cli-chat-proxy.grok.com/v1/billing?format=credits`; plan/on-demand weekly percent.
11. Antigravity: `ANTIGRAVITY_USAGE_FILE`, keyring `service=gemini username=antigravity`, T3 Code token renewal, native snapshot, `retrieveUserQuotaSummary`; per model group 5h/weekly windows.

Auth errors, access errors, rate limits, invalid config, unavailable, and no-quota are explicit. No credentials or request headers are logged or cached. Unknown providers are ignored.

## Widget

Popover per enabled provider: title + plan + status + stale/captured time + error; percentage rows name, used percent, progress, reset date/countdown; balance rows total + granted/topped-up or purchased/used + availability; reset hidden when disabled. Refresh button and automatic refresh. `show_reset`, `reset_countdown`, `refresh_interval`, provider toggles. Popover uses scrolling. Empty state shows provider message or loading.

## Verification

Unit tests for safe formatting, percent calculation, provider status/error isolation, timestamp/reset formatting, provider payload parsing, provider filtering, credentials absence, refresh interval clamping, concurrent refresh coalescing. Existing repo schema/config completeness checks. Full repo checks per repo Definition of Done.
