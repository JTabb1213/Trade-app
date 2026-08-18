"""models/fills.py — response shape for a single HL fill (userFills schema)."""
from __future__ import annotations

from pydantic import BaseModel


class Fill(BaseModel):
    coin: str
    side: str            # "B" (buy) or "A" (sell/ask)
    px: str
    sz: str
    time: int             # ms epoch
    fee: str
    feeToken: str
    closedPnl: str
    dir: str               # e.g. "Open Long", "Close Short"
    oid: int
    tid: int
    hash: str

    class Config:
        extra = "allow"    # HL adds fields over time; don't break on new ones
