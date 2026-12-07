"""Read-only, authenticated snapshot from the isolated RangeBreak paper worker."""
import json
import os
import stat
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.routes.auth import require_dashboard_access

router = APIRouter(prefix="/api/gui/rangebreak", dependencies=[Depends(require_dashboard_access)])
REPORT = Path("/app/data/rangebreak-bitunix-report/status.json")
MAX_BYTES = 1024 * 1024
Symbol = Literal["BTCUSDT","ETHUSDT","BNBUSDT","XRPUSDT","SOLUSDT","TRXUSDT","HYPEUSDT","ZECUSDT","DOGEUSDT","LINKUSDT"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Position(Strict):
    symbol: Symbol
    side: Literal["LONG","SHORT"]
    entry_time: int
    entry: float
    sl: float
    tp: float
    net: float
    mark: float


class Deal(Strict):
    symbol: Symbol
    side: Literal["LONG","SHORT"]
    entry_time: int
    exit_time: int
    entry: float
    sl: float
    tp: float
    exit: float
    net: float
    reason: Literal["SL","TP"]


class Portfolio(Strict):
    id: str = Field(pattern=r"^[AB]-(60|120|240)-(both|long|short)$")
    mode: Literal["A","B"]
    tf: Literal[60,120,240]
    direction: Literal["both","long","short"]
    initial: Literal[10000.0]
    booked: float
    floating: float
    equity: float
    margin: float
    trades: int = Field(ge=0)
    wins: int = Field(ge=0)
    win_rate: float | None
    pf: float | None
    positions: list[Position] = Field(max_length=20)
    history: list[Deal] = Field(max_length=30)


class SymbolHealth(Strict):
    symbol: Symbol
    cursor: int | None
    ready: bool


class Snapshot(Strict):
    schema: Literal[2]
    state: Literal["ok","degraded"]
    timestamp: int
    source: Literal["Bitunix Futures public klines (baseVol)"]
    paper_only: Literal[True]
    symbols: list[SymbolHealth] = Field(min_length=10,max_length=10)
    portfolios: list[Portfolio] = Field(min_length=18,max_length=18)

    @model_validator(mode="after")
    def consistent_identities(self):
        expected = {f"{m}-{t}-{d}" for m in ("A","B") for t in (60,120,240) for d in ("both","long","short")}
        if isinstance(self, EmaSnapshot):
            expected = {"A-60-both", "B-60-both"}
        if {p.id for p in self.portfolios} != expected or len({s.symbol for s in self.symbols}) != 10:
            raise ValueError("duplicate or missing identities")
        for p in self.portfolios:
            if p.id != f"{p.mode}-{p.tf}-{p.direction}" or p.wins > p.trades:
                raise ValueError("inconsistent portfolio")
        return self


class EmaSnapshot(Snapshot):
    portfolios: list[Portfolio] = Field(min_length=2,max_length=2)


EMA_REPORT = REPORT.parent.parent / "rangebreak-ema50-report/status.json"


def load_report(path: Path):
    # Reject symlinks, directories, pipes and oversized snapshots. Fixed path only.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("invalid snapshot")
        raw = stream.read(MAX_BYTES+1)
        if len(raw) > MAX_BYTES:
            raise ValueError("oversized snapshot")
    model = EmaSnapshot if path == EMA_REPORT else Snapshot
    return model.model_validate(json.loads(raw)).model_dump()


@router.get("/report")
def report(response: Response, ema: bool = False):
    response.headers["Cache-Control"] = "no-store"
    try:
        return load_report(EMA_REPORT if ema else REPORT)
    except FileNotFoundError:
        return {"state":"waiting","paper_only":True}
    except (ValueError,OSError):
        raise HTTPException(503,"خواندن گزارش RangeBreak ممکن نشد.")
