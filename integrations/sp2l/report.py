"""Run with the dedicated terminal's Windows Python. Read-only MT5 reporting."""
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import MetaTrader5 as mt5


def snapshot(login, server):
    account = mt5.account_info()
    terminal = mt5.terminal_info()
    if not (terminal and terminal.connected and account and account.login == login
            and account.server == server and account.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO):
        return {"state": "offline"}
    now = datetime.now(timezone.utc)
    symbol = os.environ.get("SP2L_SYMBOL", "XAUUSD_i")
    positions = mt5.positions_get(symbol=symbol)
    deals = mt5.history_deals_get(datetime(1970, 1, 1, tzinfo=timezone.utc), now)
    if positions is None or deals is None:
        return {"state": "offline"}

    trades = [d for d in deals if d.symbol == symbol and d.type in (0, 1)]
    opened = {d.position_id for d in trades
              if d.position_id and d.magic in (8, 9) and d.entry == mt5.DEAL_ENTRY_IN}
    live = [p for p in positions if p.identifier in opened or p.magic in (8, 9)]
    opened.update(p.identifier for p in live)
    owned = [d for d in trades if d.position_id in opened]
    cutoff = (now - timedelta(days=7)).timestamp()
    recent = sorted((d for d in owned if d.time >= cutoff),
                    key=lambda d: (d.time_msc, d.ticket), reverse=True)[:30]

    def net(d):
        return d.profit + d.commission + d.swap + d.fee

    def row(r, price, profit):
        return dict(ticket=r.ticket, side="buy" if r.type == 0 else "sell",
                    lots=r.volume, price=price, profit=profit)

    return {"state": "ok", "currency": account.currency,
            "summary": {"opened": len(opened), "open": len(live),
                        "booked": sum(net(d) for d in owned),
                        "floating": sum(p.profit + p.swap for p in live)},
            "positions": [row(p, p.price_open, p.profit + p.swap) for p in live],
            "deals": [dict(row(d, d.price, net(d)), time=d.time) for d in recent]}


if __name__ == "__main__":
    output = Path(os.environ["SP2L_REPORT_PATH"])
    login = int(os.environ["SP2L_DEMO_LOGIN"])
    server = os.environ["SP2L_DEMO_SERVER"]
    terminal_path = os.environ["SP2L_TERMINAL"]
    while True:
        try:
            connected = mt5.initialize(terminal_path, timeout=10000)
            data = snapshot(login, server) if connected else {"state": "offline"}
        finally:
            mt5.shutdown()
        data["timestamp"] = int(time.time())
        temporary = output.with_suffix(".tmp")
        temporary.write_text(json.dumps(data), encoding="utf-8")
        temporary.replace(output)
        time.sleep(20)
