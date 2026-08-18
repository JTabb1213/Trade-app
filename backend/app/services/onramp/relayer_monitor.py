"""relayer_monitor.py — the low-reserve ALERTER for the bridge_relay gas reserve. One-shot: read the
contract's reserves, and if the ETH reserve covers fewer than RELAYER_LOW_RUNWAY_DEPOSITS more bridges (or the
relayer's own gas float is nearly empty), ping Telegram so the operator can go rebalance manually (routes/
relayer.py's ops page). NOT autonomous — it never moves money, it only nudges you.

Run on a timer (systemd .timer / cron), e.g. every 15 min:  python -m app.services.accounts.relayer_monitor
De-dupes with a tiny state file so it alerts on the transition into "low" and then at most once per cooldown
while it stays low — no spam.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import requests

from app.core import config as cfg
from app.services.onramp import hl_deposit, relayer_ops

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("relayer_monitor")

_STATE_PATH = Path(cfg.PORTFOLIO_DB_PATH).parent / "relayer_alert_state.json"
_RELAYER_MIN_ETH = 0.002          # relayer's own gas float low-water mark
_REALERT_COOLDOWN_SECS = 12 * 3600  # if it stays low, re-nudge at most this often


def _load_state() -> dict:
    try:
        return json.loads(_STATE_PATH.read_text())
    except Exception:  # noqa: BLE001
        return {"was_low": False, "last_alert": 0}


def _save_state(state: dict) -> None:
    try:
        _STATE_PATH.write_text(json.dumps(state))
    except Exception as e:  # noqa: BLE001
        log.warning("couldn't write alert state: %s", e)


def _send_telegram(text: str) -> None:
    token = cfg.RELAYER_ALERT_BOT_TOKEN
    chat = cfg.RELAYER_ALERT_CHAT_ID
    if not token or not chat:
        log.warning("Telegram alert not configured (RELAYER_ALERT_BOT_TOKEN/CHAT_ID unset); would have sent:\n%s",
                    text)
        return
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          json={"chat_id": chat, "text": text}, timeout=15)
        r.raise_for_status()
    except requests.exceptions.RequestException as e:
        log.warning("Telegram send failed: %s", e)


def check_once() -> None:
    try:
        s = relayer_ops.reserves_summary()
    except hl_deposit.DepositUnavailable as e:
        log.info("relayer not configured; skipping (%s)", e)
        return
    except Exception as e:  # noqa: BLE001 — a monitor must never crash a timer
        log.warning("reserves read failed: %s", e)
        return

    runway = s["runway_deposits"]
    low_runway = runway is not None and runway < cfg.RELAYER_LOW_RUNWAY_DEPOSITS
    low_gas = s["relayer_eth"] < _RELAYER_MIN_ETH
    low = low_runway or low_gas
    log.info("reserves: %.6f ETH (runway=%s), skims $%.4f, relayer %.6f ETH -> low=%s",
             s["eth_reserve"], runway, s["usdc_skims"], s["relayer_eth"], low)

    state = _load_state()
    now = int(time.time())
    if low and (not state.get("was_low") or now - state.get("last_alert", 0) >= _REALERT_COOLDOWN_SECS):
        parts = ["⚠️ Bridge relay reserve LOW"]
        if low_runway:
            parts.append(f"ETH reserve {s['eth_reserve']:.5f} covers only ~{runway} more bridges.")
        if low_gas:
            parts.append(f"Relayer gas float low: {s['relayer_eth']:.5f} ETH.")
        parts.append(f"USDC skims available to convert: ${s['usdc_skims']:.2f}.")
        parts.append("Rebalance on the ops page.")
        _send_telegram("\n".join(parts))
        state = {"was_low": True, "last_alert": now}
        _save_state(state)
    elif not low and state.get("was_low"):
        _send_telegram(f"✅ Bridge relay reserve recovered: {s['eth_reserve']:.5f} ETH (~{runway} bridges).")
        _save_state({"was_low": False, "last_alert": now})
    elif state.get("was_low") != low:
        _save_state({"was_low": low, "last_alert": state.get("last_alert", 0)})


if __name__ == "__main__":
    check_once()
