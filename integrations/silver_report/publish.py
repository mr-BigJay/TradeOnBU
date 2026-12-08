"""Export recent simulated silver events. Run as the observer's OS user."""
import json
import math
import os
import sqlite3
import tempfile
import time
from pathlib import Path

DB = Path("/home/sp2l/silver-observer/observations.db")
OUT = Path(os.environ.get("SILVER_REPORT_DIR", "/opt/tradeonbu/data/sp2l-silver-report")) / "status.json"


def snapshot(db):
    db.execute("BEGIN")
    counts = dict(db.execute("SELECT event,count(*) FROM events GROUP BY event"))
    events = []
    for ident, ms, kind, raw in db.execute(
        "SELECT id,tick_ms,event,detail FROM events ORDER BY id DESC LIMIT 50"
    ):
        try:
            detail = json.loads(raw)
        except (ValueError, TypeError):
            detail = {}
        if not isinstance(detail, dict):
            detail = {}
        row = dict(id=ident, tick_ms=ms, event=kind)
        for key in ("sign", "entry", "sl"):
            value = detail.get(key)
            if type(value) in (float, int) and math.isfinite(value):
                row[key] = value
        events.append(row)
    return dict(timestamp=int(time.time()), counts=counts, events=events)


if __name__ == "__main__":
    db = sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True, timeout=5)
    try:
        data = snapshot(db)
    finally:
        db.close()
    with tempfile.NamedTemporaryFile(dir=OUT.parent, mode="w", delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
        tmp.chmod(0o644)
        os.replace(tmp, OUT)
    finally:
        tmp.unlink(missing_ok=True)
