"""
strategies.py — static, human-facing metadata for each strategy: the blurb behind the ⓘ on the
Strategies tab, plus a short label and direction. This is descriptive content, not config that
changes behavior -- kept apart from config.py so editing a description never risks touching wiring.

Keys match the strategy names used everywhere else (the ACCOUNTS keys in config.py, the `strategy`
column in bot_events). A strategy with no entry here still renders -- it just shows no blurb.
"""
from __future__ import annotations

STRATEGY_META: dict[str, dict[str, str]] = {
    "hl_long_dip": {
        "label": "Long dip",
        "direction": "long",
        "blurb": (
            "Buys coins that close a set depth below their 20-bar VWAP on a 5-minute bar, betting on "
            "mean reversion back toward the average. One market buy per confirmed bar close. Exits on "
            "a VWAP-recovery take-profit, a fixed stop, or a time limit. Signal is computed on "
            "Binance-global data; sized by an all-market BTC trend dial."
        ),
    },
    "hl_short_dip": {
        "label": "Short dip (ladder)",
        "direction": "long",
        "blurb": (
            "Same VWAP-dip mean-reversion idea, but scales into deeper dips with a ladder of buys at "
            "-2/3/4/5% below VWAP, weighted-averaging the entry. Faster turnover than long_dip, which "
            "historically dodges correlated crashes better. Exits stop / VWAP-recovery TP / time off "
            "the averaged basis. (Named 'short' for the short holding period, not a short position.)"
        ),
    },
    "hl_gap": {
        "label": "Stock gap",
        "direction": "long",
        "blurb": (
            "Trades opening gaps on a basket of high-beta tech stock perps: up-gaps as gap-and-go "
            "momentum, down-gaps as mean-reversion. Always long, never shorts. Enters at the open, "
            "exits at the next close. Runs on the HL 'xyz' stock-perp dex."
        ),
    },
    "hl_earnings": {
        "label": "Earnings reaction",
        "direction": "both",
        "blurb": (
            "Post-earnings drift on high-beta growth names: shorts every earnings gap at the open, then "
            "flips the ones that hold their gap into longs, exiting about a day later. Runs on the HL "
            "'xyz' stock-perp dex."
        ),
    },
    # app/bots/ dogfood clones -- same underlying strategy logic as the hl_* entries above, newer
    # implementation (paper twins + one small real test account), tracked under separate keys since
    # it's a distinct running process from the hl_* production bots.
    "short_dip": {
        "label": "Short dip (ladder)",
        "direction": "long",
        "blurb": (
            "Same VWAP-dip mean-reversion idea, but scales into deeper dips with a ladder of buys at "
            "-2/3/4/5% below VWAP, weighted-averaging the entry. Faster turnover than long_dip, which "
            "historically dodges correlated crashes better. Exits stop / VWAP-recovery TP / time off "
            "the averaged basis. (Named 'short' for the short holding period, not a short position.)"
        ),
    },
    "gap": {
        "label": "Stock gap",
        "direction": "long",
        "blurb": (
            "Trades opening DOWN-gaps on a basket of high-beta tech stock perps as mean-reversion, and "
            "only when the whole market gapped down too (a market-gap filter). Always long, never "
            "shorts; the up-gap leg is currently disabled. Enters at the open, exits at the next "
            "close. Runs on the HL 'xyz' stock-perp dex."
        ),
    },
    "long_dip": {
        "label": "Long dip",
        "direction": "long",
        "blurb": (
            "Buys coins that close a set depth below their 20-bar VWAP on a 5-minute bar, betting on "
            "mean reversion back toward the average. One market buy per confirmed bar close. Exits on "
            "a VWAP-recovery take-profit, a fixed stop, or a time limit. Signal is computed on "
            "Binance-global data; sized by an all-market BTC trend dial."
        ),
    },
    "earnings": {
        "label": "Earnings reaction",
        "direction": "both",
        "blurb": (
            "Post-earnings drift on high-beta growth names: shorts every earnings gap at the open, then "
            "flips the ones that hold their gap into longs, exiting about a day later. Runs on the HL "
            "'xyz' stock-perp dex."
        ),
    },
    "opening_momentum": {
        "label": "Opening momentum",
        "direction": "long",
        "blurb": (
            "Buys the strongest intraday movers: stock perps that rip up in the first 5 minutes of the "
            "regular session go long at 9:35 and hold to the close, riding the continuation. Top few by "
            "move size, equal-weight, with a hard -2% stop; flat overnight. Long-only (down-moves mean-"
            "revert, so the short side has no edge). Runs on the HL 'xyz' stock-perp dex."
        ),
    },
}


def strategy_blurb(name: str) -> dict[str, str]:
    return STRATEGY_META.get(name, {"label": name, "direction": "", "blurb": ""})
