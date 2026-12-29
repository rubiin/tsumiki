# Markets: BitDjinn Feature Replica

## Intent

Add a Tsumiki-native `markets` feature based on Noctalia’s BitDjinn plugin. Preserve its user-facing market, wallet, alert, and desktop-HUD behavior while using Fabric/GTK and Tsumiki’s existing patterns.

## Reference

Use `noctalia-dev/community-plugins/bitdjinn` from the user’s URL, checked at repository revision `2aa247e8fcfee57e520048e02eca3e33dfebfe67` on 2026-12-29. Primary behavior references are `README.md`, `plugin.toml`, `bar.luau`, `panel.luau`, `desktop.luau`, `service.luau`, and `lib/format.luau`. Use `thumbnail.webp` as the visual target, together with the source component dimensions and styles. The target uses dark charcoal surfaces, a violet active control, green/red trend states, compact rounded cards, and subtle outlines.

## Goals

- Add a bar widget named `markets`. It shows the configured coin’s glyph, symbol, current price, and 24-hour change pill. Vertical scrolling cycles through the fixed market list in memory; it does not change the saved default. Clicking opens the dashboard.
- Recreate BitDjinn’s UI 1:1 as closely as GTK allows. Match component order, sizes, spacing, typography, icon scale, text, colors, pill/card shapes, and interaction states. Do not redesign it to look like a generic Tsumiki widget.
- Build the dashboard as an attached 480×560 popover with Market and Wallets tabs.
  - Market tab: searchable cards for eight assets, each with a price, 24-hour change, and sparkline built from the most recent 36 points of CoinGecko’s 7-day series.
  - Wallets tab: portfolio valuation, add-address form, labels, chain and balance details, transaction count where available, copy and remove actions.
  - Both tabs retain currency selection, manual refresh, and the transaction-notification toggle. The settings action opens Tsumiki settings.
- Add an optional 240-pixel desktop HUD module with the configured coin’s price, 24-hour change, sparkline, total watched-wallet valuation, and a dashboard-opening action. It is disabled by default, matching Tsumiki’s optional desktop-module convention.
- Use the reference’s fixed asset order: `BTC`, `ETH`, `SOL`, `BNB`, `XRP`, `DOGE`, `USDT`, `USDC`. Wallet chains are `BTC`, `ETH`, and `SOL`.
- Support currencies `USD`, `CNY`, `EUR`, `USDT`, and `USDC`. Treat USD/USDT/USDC as 1:1; derive CNY/EUR rates from CoinGecko’s Bitcoin USD/CNY/EUR simple-price response and convert locally between polls.
- Fetch market data from CoinGecko’s `coins/markets` endpoint with 7-day sparkline and 24-hour change. Fetch FX rates from CoinGecko’s `simple/price` endpoint. Fetch BTC address data from `https://mempool.space/api/address/{address}`, ETH balance/nonce from `https://ethereum-rpc.publicnode.com`, and SOL balance from `https://api.mainnet-beta.solana.com`.
- Persist currency, notification preference, wallet watchlist and balances, cached exchange rates, and price history in `markets_state.json` under Tsumiki’s XDG state directory.
- Detect wallet balance or transaction-count changes and send desktop notifications when enabled.
- Expose settings with reference defaults and bounds:
  - Currency: `usd`.
  - Market interval: 60 seconds, minimum 30, maximum 600.
  - Wallet interval: 60 seconds, minimum 15, maximum 1800.
  - Transaction notifications: enabled.
  - Bar coin: `BTC`.

## Reference behavior to preserve

- Scroll cycles through the fixed eight-coin list; the selection is runtime-only. The configured bar coin is the initial selection.
- Wallet address validation follows the reference’s supported forms: ETH `0x` plus 40 hex characters; BTC `bc1` length 42–62 or legacy `1`/`3` Base58 length 26–35; SOL Base58 length 32–44. Reject duplicate addresses case-insensitively across the watchlist. Use stable IDs for persisted rows.
- The first successful wallet poll sets a silent baseline. Later BTC alerts consider balance changes and chain+mempool transaction count; ETH alerts consider balance changes and account nonce; SOL alerts consider balance changes only. Do not alert on wallet removal.
- Retain last-known market and wallet values after request failures. Before the first successful market response, show the reference’s unavailable placeholder; retry market failures with capped exponential backoff.
- Keep the 36 most recent sparkline points. If a response lacks history, append the latest price to the cached history.

## Non-goals

- Private keys, signing, trading, transfers, or requiring API credentials.
- Support for coins or wallet chains beyond those listed above.
- Compatibility with Noctalia’s Lua plugin APIs or IPC messages.
- A standalone Noctalia Control Center tile. Tsumiki has no direct equivalent; the dashboard notification toggle covers this action.

## Approaches considered

1. **Attached dashboard popover (selected):** A shared `MarketsService` owns network state, conversion, polling, persistence, wallet alerts, and refresh commands. The bar widget opens a two-tab dashboard popover; a separate optional Tsumiki desktop module renders the HUD. This reuses existing widget, popover, service, and module patterns.
2. **Separate dashboard window:** Keep the ticker, dashboard, background service, desktop HUD, and notification action as separate native entries. This mirrors BitDjinn’s component split, but requires additional window lifecycle and configuration code without adding user-facing features.

The user selected approach 1 because it fits Tsumiki’s existing widget/popover design while preserving the reference behavior.

## Constraints and implementation calls

- The application uses Fabric with GTK3, not Noctalia’s declarative Lua UI. Recreate the reference’s layout and interactions using existing GTK3 widgets, shared graph support, popover mixins, and SCSS conventions.
- Network I/O must run off the GTK main loop. UI updates, timers, handlers, and async callbacks must follow service/widget lifecycle cleanup patterns.
- Keep configuration in sync across `tsumiki.schema.json`, `utils/config.py`, and `config.toml`; add `markets` to all applicable layout widget enums. The HUD is controlled by a separate optional module setting.
- Use installed HTTP and JSON helpers; add no dependency unless the existing stack cannot support the feature.
- Keep address lookup read-only and validate chain/address input before requests.
- Preserve the upstream MIT license notice if any source code is copied or adapted. Otherwise, reimplement behavior and visual structure natively.
- Add tests for formatting, polling/data handling, wallet validation and state changes; run the repository’s lint, tests, SCSS compilation if styles change, and pre-commit hooks.

## Open to implementation

- Exact widget/service/module file breakdown, service signal shape, and GTK widget composition, following nearby Tsumiki conventions.
- Error/loading/empty states that preserve the reference’s compact layout and remain useful when public APIs are unavailable.
- Test fixtures and mocks for external APIs; tests must not require network access or a display.
