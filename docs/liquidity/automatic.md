## Automatic Paper workflow

The dashboard switches start disabled for liquidity. The optional Compose profile
`liquidity-browser` runs an isolated Playwright browser without a published port,
API keys or application data mount. For a staging installation with permission to
capture CoinGlass pages and pass them to the selected model, set
`LIQUIDITY_BROWSER_WS=ws://liquidity-browser:3000/` in its .env and run
`docker compose --profile liquidity-browser up -d --build`. Select the model for
each stage and enable the module once. The existing Paper wallet requires an
initial balance, Paper auto-open enabled and execution unpaused.

At each configured Tehran analysis hour, the scheduler requests three rendered
pages. The browser uses English and UTC, selects controls, checks for a chart
and records the visible source times (the most recent visible wall event for
Large Orders). A missing or older-than-12h timestamp, inaccessible page or
unrecognized control produces an error in history. A complete capture is
published atomically. Scheduled analysis never falls back to a manually supplied
bundle. The setup and forecast come from one model call with all three images.

Only an active setup is eligible for the second model. One unique database slot
per setup and closed BTCUSDT hourly candle prevents repeated decisions and
entries for the same candle. A confirmed entry goes through the existing Paper
wallet, quote freshness, fill range and risk checks. Disable liquidity in its
settings to stop new analysis and entries. Existing Paper positions continue
under their normal management. The module does not submit exchange orders.

For pages requiring sign-in, a dedicated interactive browser session can be
created once by the account owner. Set LIQUIDITY_COINGLASS_SESSION to the
container path of a privately mounted, read-only Playwright storage-state file.
The collector imports only CoinGlass cookies and origin storage. With no file
configured it uses a guest context. Renew the session interactively when it
expires. Keep the file outside the repository and restrict filesystem access.
