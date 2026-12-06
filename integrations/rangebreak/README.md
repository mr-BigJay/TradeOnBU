# RangeBreak A/B (paper only)

Independent paper monitor for the tested closed-candle Breakout rules. Ten fixed USDT-M symbols; 1H, 2H, 4H; independent A (one position per side per symbol) and B (one position per symbol); each has both/long/short paper portfolios (18 independent hypothetical accounts). No strategy C or multi-timeframe filter. No optimization. Window 24, shift 2, mean trade count, RR 2, 500 USDT notional, modeled 50 USDT margin / 10x, 0.06% fee and 0.02% slippage each side. Signal on completed bar, paper entry at following minute open; stop before target on ambiguous bars. Entries precede exits within a minute. No retroactive trades during first warmup, no forced closing on shutdown. Existing positions persist. Catch-up following outage simulates missed minutes; fills are retrospective paper fills, not executable quotes. Each portfolio starts at 10,000 USDT; margin is reported, not enforced (earlier A/B research verified adequate available margin over its dataset). Funding, liquidation, actual order sizing, market impact and exchange hedge/one-way mode are not modeled. No real orders.

## Security review and scope

Upstream: https://github.com/MegaJoctan/omegafx-youtube-shared-files/tree/main (tree/ref  fc232fb4ffa9ed854d8c398e6e7a6de28c5dc51f). Static reading of the six Python scripts and requirements found no explicit credential exfiltration, unknown outbound HTTP, subprocess or shell execution in the scripts. Upstream calls MetaTrader5.initialize and trade methods through strategytester5; those can access a connected terminal and place real trades. Dependencies (including strategytester5==2.2.7 in the multicurrency example) were NOT dynamically audited; absence of malicious behavior cannot be certified. No license file was present in the inspected tree. No upstream source or dependency is installed or copied into this module. This is an independent implementation of the mathematical rules used in the local backtest, including its documented closed-bar correction and A/B position policy. The upstream current-bar/live timing bug is not replicated: it is not the version with which the historical profits were obtained. The Grid/martingale code is excluded.

Worker uses Python standard library only, public HTTPS GET to fixed Binance host and two market endpoints, TLS verification, no redirects, no credentials, no order endpoints, no shared main DB, no Docker socket, no main .env, no host network, no public port. Separate Compose project; read-only root filesystem, numeric nonroot user, dropped capabilities, no-new-privileges, bounded memory/PIDs. Only two dedicated mounts are writable. Application's existing dashboard authentication protects read-only report API; atomic snapshot, bounded read, fixed path and schema validation. Code-level host restriction is not an OS-level egress firewall; base image and deployment host still require normal patching, provenance and security review. No real account data is required.

## Installation (opt-in)

From TradeOnBU root, after reviewing and merging the PR:
```bash
sudo install -d -m 0700 -o 10001 -g 10001 integrations/rangebreak/state
sudo install -d -m 0755 -o 10001 -g 10001 data/rangebreak-report
docker compose build tradeonbu
docker compose up -d --no-deps tradeonbu
docker compose -p tradeonbu-rangebreak -f integrations/rangebreak/compose.yaml up -d --build
docker compose -p tradeonbu-rangebreak -f integrations/rangebreak/compose.yaml logs --tail=50 rangebreak
```
Menu → RangeBreak A/B. Initially degraded/warming up is expected until sufficient contiguous public candles are received. Check all symbols' freshness; never treat stale data as live. The independent worker may be stopped without affecting other modules:
```bash
docker compose -p tradeonbu-rangebreak -f integrations/rangebreak/compose.yaml stop rangebreak
```
Do not delete the private state directory unless intentionally resetting paper histories. If Binance is unavailable, the worker cannot operate; it does not switch exchanges or bypass access restrictions. The application does not start the worker on import or startup. Local checks (no network): `cd integrations/rangebreak && python -m unittest -v test_worker.py`. Historical parity was verified locally using the same ten symbols and six-month 1-minute dataset: all 2,491 records across 18 independent single-timeframe A/B configurations matched the prior research CSVs (entry/exit time, side, prices, SL/TP, net and exit reason; terminal open trades were marked as END solely for comparison). Six worker unit tests passed on the same Git blob. Production data connectivity and the deployment still require verification. A separate lock prevents two worker processes using the same state directory. No credentials should be added.
