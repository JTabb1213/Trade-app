"""routes/relayer.py — the OPERATOR-only bridge-relay ops surface (separate from the user app): watch the
contract's reserves and manually swap accumulated USDC skims -> ETH (rebalance) to keep the gas reserve
topped up. Gated by a shared admin token (RELAYER_ADMIN_TOKEN in backend/.env), NOT user sessions — this is
you, the operator, not an account holder. Disabled (503) when the token is unset.

`GET /relayer/ops` serves a tiny self-contained HTML page (the "small separate frontend"); the JSON endpoints
it calls require the admin token in an `X-Admin-Token` header. The one money-moving call is `POST
/relayer/rebalance`; everything else is read-only. The relayer key never leaves the backend env.
"""
from __future__ import annotations

import hmac
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.core import config as cfg
from app.services.onramp import hl_deposit, relayer_ops

router = APIRouter(prefix="/relayer", tags=["relayer-ops"])

# The operator page's real source is the repo-root admin_frontend/ folder (edit it as HTML, no restart
# needed — it's read per request). `_OPS_HTML` below is a byte-identical fallback so the tunnel view keeps
# working even if that file isn't deployed alongside the backend.
_ADMIN_INDEX = Path(__file__).resolve().parents[3] / "admin_frontend" / "index.html"


def _require_admin(x_admin_token: str | None) -> None:
    if not cfg.RELAYER_ADMIN_TOKEN:
        raise HTTPException(status_code=503,
                            detail="relayer ops are not enabled (RELAYER_ADMIN_TOKEN is unset)")
    if not x_admin_token or not hmac.compare_digest(x_admin_token, cfg.RELAYER_ADMIN_TOKEN):
        raise HTTPException(status_code=401, detail="bad or missing admin token")


class RebalanceBody(BaseModel):
    amount_usd: float = Field(gt=0)
    slippage_bps: int = Field(default=200, ge=0, le=5000)


@router.get("/reserves")
def reserves(x_admin_token: str | None = Header(default=None)) -> dict:
    """The bridge contract's live reserves + params + the relayer's ETH float. Read-only."""
    _require_admin(x_admin_token)
    try:
        return relayer_ops.reserves_summary()
    except hl_deposit.DepositUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.post("/rebalance")
def rebalance(body: RebalanceBody, x_admin_token: str | None = Header(default=None)) -> dict:
    """Swap $amount_usd of the contract's accumulated USDC skims into ETH (Uniswap V3). The single
    money-moving op — behind the admin token. The contract itself reverts on over-spend."""
    _require_admin(x_admin_token)
    try:
        return relayer_ops.rebalance(body.amount_usd, body.slippage_bps)
    except hl_deposit.DepositUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    except (ValueError, RuntimeError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/ops", response_class=HTMLResponse)
def ops_page() -> str:
    """The standalone operator page (login-less HTML; the API calls it makes require the admin token you
    paste in). Kept deliberately apart from the user-facing app. Served from admin_frontend/index.html when
    present, else the inline fallback below."""
    try:
        return _ADMIN_INDEX.read_text()
    except OSError:
        return _OPS_HTML


_OPS_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Bridge Relay · Ops</title>
<style>
  :root { color-scheme: dark; }
  body { margin:0; background:#0a0e17; color:#e6e9ef; font:15px/1.5 -apple-system,system-ui,sans-serif; }
  .wrap { max-width:560px; margin:0 auto; padding:28px 18px 60px; }
  h1 { font-size:19px; margin:0 0 4px; }
  .sub { color:#8a8f98; font-size:13px; margin:0 0 22px; }
  .card { background:#131a26; border:1px solid #232c3b; border-radius:14px; padding:16px; margin-bottom:16px; }
  label { display:block; font-size:12px; color:#8a8f98; margin:0 0 5px; }
  input { width:100%; box-sizing:border-box; background:#0a0e17; border:1px solid #2a3446; border-radius:9px;
          color:#e6e9ef; font:inherit; padding:10px 12px; margin-bottom:12px; }
  button { font:inherit; font-weight:700; border:none; border-radius:10px; padding:11px 16px; cursor:pointer; }
  .primary { background:#3457ff; color:#fff; }
  .ghost { background:#1c2434; color:#e6e9ef; }
  .row { display:flex; justify-content:space-between; padding:9px 0; border-bottom:1px solid #1c2434; }
  .row:last-child { border-bottom:none; }
  .k { color:#8a8f98; } .v { font-weight:600; font-variant-numeric:tabular-nums; }
  .warn { color:#ff9f43; } .good { color:#2ec785; }
  .msg { font-size:13px; margin-top:10px; word-break:break-all; }
  .err { color:#ff5a5f; } .flex { display:flex; gap:10px; }
  .flex > * { flex:1; }
</style></head><body><div class="wrap">
  <h1>Bridge Relay · Ops</h1>
  <p class="sub">Watch the gas reserve; swap collected USDC skims → ETH. Operator-only.</p>

  <div class="card" id="auth">
    <label>Admin token</label>
    <input id="tok" type="password" placeholder="RELAYER_ADMIN_TOKEN" autocomplete="off">
    <button class="primary" onclick="connect()">Connect</button>
    <div class="msg err" id="autherr"></div>
  </div>

  <div id="panel" style="display:none">
    <div class="card" id="res"></div>
    <div class="card">
      <label>Swap USDC → ETH (top up the reserve)</label>
      <div class="flex">
        <div><label>Amount (USDC)</label><input id="amt" type="number" step="0.01" placeholder="e.g. 5.00"></div>
        <div><label>Max slippage (bps)</label><input id="slp" type="number" value="200"></div>
      </div>
      <button class="primary" onclick="rebalance()">Rebalance</button>
      <button class="ghost" onclick="load()">Refresh</button>
      <div class="msg" id="rebmsg"></div>
    </div>
  </div>

<script>
let TOK = "";
function hdr(){ return { "X-Admin-Token": TOK, "Content-Type": "application/json" }; }
function usd(n){ return "$" + Number(n).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2}); }
function eth(n){ return Number(n).toFixed(6) + " ETH"; }

async function connect(){
  TOK = document.getElementById('tok').value.trim();
  document.getElementById('autherr').textContent = "";
  try { await load(); document.getElementById('auth').style.display='none';
        document.getElementById('panel').style.display='block'; }
  catch(e){ document.getElementById('autherr').textContent = e.message || e; }
}
async function load(){
  const r = await fetch('reserves', { headers: hdr() });
  if(!r.ok){ throw new Error('reserves: ' + r.status + ' ' + (await r.text())); }
  const d = await r.json();
  const runway = d.runway_deposits;
  const low = runway !== null && runway < 40;
  document.getElementById('res').innerHTML =
    row('Contract', d.contract) +
    row('ETH reserve', eth(d.eth_reserve), low?'warn':'good') +
    row('Runway', runway===null?'—':(runway + ' more bridges'), low?'warn':'') +
    row('USDC skims held', usd(d.usdc_skims)) +
    row('Skims ≈ in ETH', eth(d.skims_as_eth)) +
    row('Skim / bridge', usd(d.skim_per_bridge)) +
    row('ETH refund / bridge', eth(d.topup_eth)) +
    row('Relayer gas float', eth(d.relayer_eth), d.relayer_eth < 0.002 ? 'warn':'');
}
function row(k,v,cls){ return '<div class="row"><span class="k">'+k+'</span><span class="v '+(cls||'')+'">'+v+'</span></div>'; }
async function rebalance(){
  const amount_usd = parseFloat(document.getElementById('amt').value);
  const slippage_bps = parseInt(document.getElementById('slp').value || '200', 10);
  const m = document.getElementById('rebmsg'); m.className='msg'; m.textContent='Submitting…';
  try {
    const r = await fetch('rebalance', { method:'POST', headers: hdr(),
      body: JSON.stringify({ amount_usd, slippage_bps }) });
    const d = await r.json();
    if(!r.ok){ throw new Error(d.detail || JSON.stringify(d)); }
    m.className='msg good'; m.textContent = 'Rebalanced ' + usd(d.amount_usd) + ' → ETH. tx ' + d.tx;
    document.getElementById('res').dataset.k = ''; await load();
  } catch(e){ m.className='msg err'; m.textContent = e.message || e; }
}
</script></div></body></html>"""
