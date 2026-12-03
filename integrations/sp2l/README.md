# SP2L demo on the dashboard host

Run one dedicated Wine prefix under a separate unprivileged Linux user with a graphical session, a single MT5 terminal and Windows x64 Python. Keep only the Alpari demo account in this terminal. The upstream script connects to the default terminal. The launcher's account check runs at startup. Do not switch accounts while running.

Keep an unmodified checkout of AlirezaSadabadi/PythonTraderBot at ef66b8c335a99db89a0881359f8aa8f28b76d0da. Install MetaTrader5, colorama, pandas, numpy, requests and tzdata with the Windows Python. Sign in locally in the terminal. Confirm XAUUSD is offered and demo algorithmic trading is allowed. Check upstream news_status.json integration before interpreting inactivity. The upstream defaults include a 00:00–06:00 UTC session filter.

Set the following environment variables for Windows Python:

- SP2L_TERMINAL: absolute Windows path to terminal64.exe
- SP2L_DEMO_LOGIN: expected demo login number
- SP2L_DEMO_SERVER: exact server name from the terminal
- SP2L_SOURCE: absolute Windows path of the upstream checkout
- SP2L_REPORT_PATH: Windows path mapping to /opt/tradeonbu/data/sp2l-report/status.json on the host

Create just the sp2l-report subdirectory as writable by the reporter and readable by the dashboard container. Give the worker access only to that output subdirectory. Verify /app/data in the container uses this host data directory. No public reporting port or dashboard credentials are required.

Start report.py with that Windows Python first. Check that the dashboard shows a fresh demo account report. When ready to start demo orders, run start_demo.py once in a separate process with the same interpreter and prefix. The reporter reads positions and deals independently, so a fresh report indicates MT5 connectivity, not strategy-process health. Opening the dashboard never starts trading.
