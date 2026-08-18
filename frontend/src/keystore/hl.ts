// hl.ts — the SIGNING layer: turns an in-memory owner key into signed Hyperliquid actions, entirely inside
// the browser. The owner key never leaves the tab; only the signed action reaches Hyperliquid's API. viem
// derives addresses and generates the agent keypair; @nktkas/hyperliquid builds + signs the action with
// HL's exact scheme, so we never hand-roll the msgpack/EIP-712 signing.

import { ExchangeClient, HttpTransport } from '@nktkas/hyperliquid';
import { generatePrivateKey, privateKeyToAccount } from 'viem/accounts';

const AGENT_NAME = 'dashboard';

// Normalize a pasted key to the 0x-prefixed hex viem expects.
export function normKey(pk: string): `0x${string}` {
  const t = pk.trim();
  return (t.startsWith('0x') ? t : `0x${t}`).toLowerCase() as `0x${string}`;
}

// Normalize an address to the 0x-prefixed form the HL SDK's Address type wants.
function normAddr(addr: string): `0x${string}` {
  const t = addr.trim();
  return (t.startsWith('0x') ? t : `0x${t}`) as `0x${string}`;
}

// A USD amount as HL wants it: a plain decimal string (1 = $1), ≤6 dp, no trailing zeros or exponent.
function fmtUsd(n: number): string {
  return n.toFixed(6).replace(/\.?0+$/, '');
}

function reason(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

function exchangeFor(ownerKey: string): ExchangeClient {
  const wallet = privateKeyToAccount(normKey(ownerKey));
  return new ExchangeClient({ wallet, transport: new HttpTransport() });
}

// The EVM address a private key controls — used to prove a pasted key matches the wallet before storing it.
export function addressForKey(privateKey: string): string {
  return privateKeyToAccount(normKey(privateKey)).address;
}

// Approve a fresh, trade-only agent on Hyperliquid, signed IN THE BROWSER by `ownerKey`. Generates the
// agent keypair locally, asks HL to approve its address, and returns the agent's PRIVATE key so the caller
// can hand it to the backend for encrypted storage — that key can trade but never withdraw or transfer.
export async function approveAgentInBrowser(
  ownerKey: string
): Promise<{ agentKey: string; agentAddress: string }> {
  const agentKey = generatePrivateKey();
  const agentAddress = privateKeyToAccount(agentKey).address;
  try {
    // Re-approving the same agent name simply rotates it — it won't disturb a bot's differently-named agent.
    await exchangeFor(ownerKey).approveAgent({ agentAddress, agentName: AGENT_NAME });
  } catch (e) {
    throw new Error(`Hyperliquid rejected the agent approval: ${reason(e)}`);
  }
  return { agentKey, agentAddress };
}

// A transport that CAPTURES the signed exchange payload instead of sending it. The SDK still builds and
// signs the action exactly as it would for a direct POST (identical bytes) — we just intercept the finished
// {action, signature, nonce} body so OUR server can relay it, giving every money movement one audited
// origin. usdSend/withdraw3 make no other calls, so only 'exchange' is expected; anything else is a bug.
class CaptureTransport {
  isTestnet = false;
  captured: unknown = null;
  request<T>(endpoint: 'info' | 'exchange' | 'explorer', _payload: unknown): Promise<T> {
    if (endpoint !== 'exchange') return Promise.reject(new Error(`unexpected endpoint: ${endpoint}`));
    this.captured = _payload;
    // Return a benign success so the SDK's response-validation doesn't throw; we read `captured` regardless.
    return Promise.resolve({ status: 'ok', response: { type: 'default' } } as T);
  }
}

// Sign an exchange action IN THE BROWSER and return the {action, signature, nonce} body — NOT posted. The
// owner key never leaves the tab; the caller hands this payload to our server (/hl/relay) to forward to HL.
async function signExchangeAction(
  ownerKey: string,
  call: (c: ExchangeClient) => Promise<unknown>
): Promise<unknown> {
  const cap = new CaptureTransport();
  const wallet = privateKeyToAccount(normKey(ownerKey));
  const client = new ExchangeClient({ wallet, transport: cap });
  try {
    await call(client);
  } catch (e) {
    // A throw BEFORE we captured means signing itself failed (bad key, validation); surface it.
    if (cap.captured == null) throw new Error(`could not sign the action: ${reason(e)}`);
  }
  if (cap.captured == null) throw new Error('could not sign the action: no payload produced');
  return cap.captured;
}

// Fund: move USDC between two HL accounts (usd_transfer / usdSend). Free + instant when the sender holds the
// balance on HL. Signs in the browser and returns the payload for the server to relay. Topping a treasury up
// from Arbitrum (the bridge) is a separate flow (deposit.ts).
export function signUsdSend(ownerKey: string, destination: string, amountUsd: number): Promise<unknown> {
  return signExchangeAction(ownerKey, (c) =>
    c.usdSend({ destination: normAddr(destination), amount: fmtUsd(amountUsd) })
  );
}

// Withdraw: move USDC OFF HL back to an Arbitrum address (withdraw3). HL charges a flat $1 fee (destination
// gets amount − $1). Signs in the browser and returns the payload for the server to relay.
export function signWithdraw(ownerKey: string, destination: string, amountUsd: number): Promise<unknown> {
  return signExchangeAction(ownerKey, (c) =>
    c.withdraw3({ destination: normAddr(destination), amount: fmtUsd(amountUsd) })
  );
}
