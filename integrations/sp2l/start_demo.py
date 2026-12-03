"""Check the dedicated MT5 demo terminal, then launch the unmodified upstream file."""
import os
import subprocess
import sys
from pathlib import Path

import MetaTrader5 as mt5

terminal = os.environ["SP2L_TERMINAL"]
login = int(os.environ["SP2L_DEMO_LOGIN"])
server = os.environ["SP2L_DEMO_SERVER"]
strategy = Path(os.environ["SP2L_SOURCE"]) / "code/SP2L/SP2L_Advanced_Bot_Optimized.py"

if not mt5.initialize(terminal, timeout=10000):
    raise SystemExit("Cannot connect to the configured MT5 terminal")
try:
    account = mt5.account_info()
    info = mt5.terminal_info()
    if not (info and info.connected and account and account.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO
            and account.login == login and account.server == server):
        raise SystemExit("Expected demo account is not connected")
    if not mt5.symbol_select("XAUUSD", True):
        raise SystemExit("The upstream strategy requires the exact broker symbol XAUUSD")
finally:
    mt5.shutdown()

sys.exit(subprocess.call([sys.executable, str(strategy.resolve())], cwd=str(strategy.parent)))
