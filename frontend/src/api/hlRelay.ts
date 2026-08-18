// hlRelay.ts — Fund (usdSend) and Withdraw (withdraw3) that SIGN in the browser but RELAY through our own
// server, so every money movement has one auditable server-side origin. The owner key never leaves the tab
// (keystore/hl signs it); only the finished {action, signature, nonce} is POSTed to /hl/relay, which
// forwards it to Hyperliquid verbatim (the server holds no key and can't forge). Backend: routes/hl_relay.py.
// Because these now go through the server, they need a live session — unlike before, they don't work offline.
import { apiPost } from './client';
import { signUsdSend, signWithdraw } from '../keystore/hl';

function relay(token: string, signed: unknown, walletId?: number): Promise<unknown> {
  return apiPost('/hl/relay', { signed_action: signed, wallet_id: walletId ?? null }, token);
}

// Fund another of your HL accounts (free, instant HL-internal transfer).
export async function transferUsdc(
  token: string,
  ownerKey: string,
  destination: string,
  amountUsd: number
): Promise<void> {
  const signed = await signUsdSend(ownerKey, destination, amountUsd);
  await relay(token, signed);
}

// Withdraw off HL to an Arbitrum address (HL charges a flat $1 fee). `walletId` attributes the transfer to
// a pending-cash row (backend's routes/hl_relay.py) so it shows as "in transit" until it lands on Arbitrum.
export async function withdrawUsdc(
  token: string,
  ownerKey: string,
  destination: string,
  amountUsd: number,
  walletId: number
): Promise<void> {
  const signed = await signWithdraw(ownerKey, destination, amountUsd);
  await relay(token, signed, walletId);
}
