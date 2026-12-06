"""Persistent dispatch gates shared by dashboard, workers and scheduled jobs."""
import os
from pathlib import Path
from typing import Literal

Scope = Literal["legacy", "liquidity"]
ROOT = Path("/app/data/ai-switches")


def enabled(scope: Scope) -> bool:
    try:
        return (ROOT / scope).read_text() == "on"
    except FileNotFoundError:
        return scope == "legacy"


def set_enabled(scope: Scope, value: bool) -> None:
    from tempfile import NamedTemporaryFile

    ROOT.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=ROOT, mode="w", delete=False) as tmp:
        tmp.write("on" if value else "off")
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, ROOT / scope)
