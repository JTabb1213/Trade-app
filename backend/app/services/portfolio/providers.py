"""providers.py — the SLOW loop's plugs: per-venue adapters that answer "what does this address hold?" and
emit a normalized, venue-tagged list of `Holding`s. The reconciler (collector.py) runs every registered
provider and writes their rows into the ledger; the mark engine (mark.py) later re-prices those rows against
the live feed. This file is the ONLY place a venue's API shape is known — add a network / perp exchange /
tokenized-stock venue by writing one more provider and appending it to HOLDINGS_PROVIDERS. Nothing downstream
(ledger, mark, aggregate, API, UI) changes. See the build spec (portfolio-engine-spec) §04/§05.

Each provider owns a set of (venue, network) slots via its `networks` tuple. The reconciler replaces only the
rows in a provider's slots on a SUCCESSFUL fetch (so a genuinely-empty result clears a closed position), and
raises to leave the prior rows untouched on a transient failure — the two must stay distinguishable, so
providers RAISE on outage and return [] only when the venue truly holds nothing.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import requests

from app.core.config import HL_API, HL_PERP_DEXES
from app.services.hl import hl_balance
from app.services.onramp import onchain
from app.services.portfolio import canonical

_TIMEOUT = 10


@dataclass
class Holding:
    """The normalized shape every provider emits. quantity is SIGNED (perp shorts negative). entry_price,
    leverage and margin_used are perps-only (for the position breakdown + trade details); cash/spot leave them
    None. See canonical.py for the asset/network vocabulary."""
    venue: str
    network: str
    kind: str            # 'cash' | 'spot' | 'perp'
    asset: str
    quantity: float
    entry_price: float | None = None
    leverage: float | None = None      # perps: the position's leverage (e.g. 8 for 8x)
    margin_used: float | None = None   # perps: USDC margin locked (isolated incl. uPnL). withdrawable =
                                       #        accountValue − Σ margin_used


@runtime_checkable
class HoldingsProvider(Protocol):
    venue: str
    networks: tuple[str, ...]   # the (venue, network) slots this provider owns / overwrites

    def fetch(self, address: str) -> list[Holding]: ...


def _info(body: dict, address: str) -> dict:
    """A keyless POST /info (public read). Raises HLBalanceError on any transport/parse failure so the
    reconciler treats it as an outage (keep prior rows), never as an empty book."""
    try:
        resp = requests.post(f"{HL_API}/info", json=body, timeout=_TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except requests.exceptions.RequestException as e:
        raise hl_balance.HLBalanceError(f"could not reach Hyperliquid for {address}: {e}") from e
    except ValueError as e:
        raise hl_balance.HLBalanceError(f"malformed response from Hyperliquid for {address}: {e}") from e


def _dex_network(dex: str) -> str:
    """'' (HL main dex) -> 'main'; a builder dex ('xyz') keeps its name."""
    return "main" if dex == "" else dex


class HyperliquidPerp:
    """HL perp holdings across every dex the address might hold on (main + xyz, per HL_PERP_DEXES). Each dex
    yields its open positions (signed size + entry price) plus ONE `cash` collateral row = accountValue −
    Σ unrealizedPnl — "the cash if all positions were flat". Marking that cash back with live prices
    (collateral + Σ size × (price − entry)) reproduces accountValue and then ticks with the market. Storing
    the collateral anchor is exactly what makes CROSS margin correct without modeling each position's margin.
    """
    venue = "hyperliquid"
    networks = tuple(_dex_network(d) for d in HL_PERP_DEXES)

    def fetch(self, address: str) -> list[Holding]:
        out: list[Holding] = []
        for dex in HL_PERP_DEXES:
            net = _dex_network(dex)
            body: dict = {"type": "clearinghouseState", "user": address}
            if dex:
                body["dex"] = dex
            data = _info(body, address)
            acct_val = float((data.get("marginSummary") or {}).get("accountValue", 0) or 0)
            upnl_sum = 0.0
            for ap in data.get("assetPositions", []):
                p = ap.get("position") or {}
                szi = float(p.get("szi", 0) or 0)
                if szi == 0:
                    continue
                asset = canonical.to_canonical(net, p.get("coin", ""))
                entry = float(p.get("entryPx", 0) or 0)
                upnl_sum += float(p.get("unrealizedPnl", 0) or 0)
                lev = (p.get("leverage") or {}).get("value")
                lev = float(lev) if lev is not None else None
                margin = p.get("marginUsed")
                margin = float(margin) if margin is not None else None
                out.append(Holding(self.venue, net, "perp", asset, szi, entry, lev, margin))
            # Collateral anchor. Skip a dex with no money at all so the ledger stays tidy (an empty dex just
            # has no rows); when acct_val is non-zero we always record it even if flat.
            if acct_val != 0:
                out.append(Holding(self.venue, net, "cash", "USDC", acct_val - upnl_sum, None))
        return out


class HyperliquidSpot:
    """HL spot book: USDC as a `cash` row, any other token as a `spot` row priced by its live mid. Kept on
    its own network ('spot') so it never collides with the perp-collateral USDC row and can be replaced
    independently."""
    venue = "hyperliquid"
    networks = ("spot",)

    def fetch(self, address: str) -> list[Holding]:
        out: list[Holding] = []
        for b in hl_balance.get_spot_balances(address)["balances"]:
            total = b["total"]
            if total == 0:
                continue
            coin = b["coin"]
            if coin == "USDC":
                out.append(Holding(self.venue, "spot", "cash", "USDC", total, None))
            else:
                out.append(Holding(self.venue, "spot", "spot", canonical.to_canonical("spot", coin), total, None))
        return out


class ArbitrumUSDC:
    """The non-HL side: USDC sitting in the wallet on Arbitrum (before it's bridged to HL). A `cash` row.
    Propagates OnchainBalanceError so a flaky RPC is an outage (prior row kept), not a $0 book."""
    venue = "arbitrum"
    networks = ("arbitrum",)

    def fetch(self, address: str) -> list[Holding]:
        bal = onchain.get_usdc_balance(address)   # raises OnchainBalanceError on RPC failure -> keep prior row
        if bal <= 0:
            return []
        return [Holding(self.venue, "arbitrum", "cash", "USDC", bal, None)]


# The registry. Adding a venue later = append one provider here (+ a PriceSource in mark.py only if it trades
# something un-priceable today). The reconciler loops this list; order doesn't matter (slots are disjoint).
HOLDINGS_PROVIDERS: list[HoldingsProvider] = [HyperliquidPerp(), HyperliquidSpot(), ArbitrumUSDC()]
