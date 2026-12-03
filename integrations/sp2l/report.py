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
    positions = mt5.positions_get(symbol="XAUUSD")
    deals = mt5.history_deals_get(now - timedelta(days=7), now)
    if positions is None or deals is None:
        return {"state": "offline"}

    def rows(records):
        return [dict(ticket=r.ticket, side="buy" if r.type == 0 else "sell", lots=r.volume,
                     price=r.price_open if hasattr(r, "price_open") else r.price, profit=r.profit)
                for r in records if r.magic in (8, 9) and r.symbol == "XAUUSD" and r.type in (0, 1)]

    return {"state": "ok", "currency": account.currency, "positions": rows(positions),
            "deals": rows(reversed(deals))[:30]}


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
