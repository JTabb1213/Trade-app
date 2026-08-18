// send.ts — Send: gaslessly move Arbitrum USDC from a wallet's cash reserve to ANY Arbitrum address (EIP-3009
// transferWithAuthorization). Browser-signed: /send/prepare returns what the browser needs to sign the two
// authorizations itself (keystore/send.ts — recipient + fee), then /send/submit relays the signatures; the
// server-side relayer submits them and pays the gas, so the wallet never needs ETH. The owner key never
// leaves the browser. Distinct from Withdraw (HL -> Arbitrum, HL's $1 fee) and the HL-internal Send (usdSend).
// Backend: routes/send.py.
import { apiPost } from './client';
import type { SendPlan, SendSubmission } from '../keystore/send';

export type SendResult = {
  from: string;
  to: string;
  amount_usd: number; // total debited
  sent_usd: number; // recipient received
  fee_usd: number; // fee actually collected (0 if the fee transfer didn't land)
  tx: string;
  fee_tx: string | null;
};

// Step 1: server validates the recipient + on-chain balance and returns the EIP-712 domain / nonces / split.
export function prepareSend(
  token: string,
  walletId: number,
  to: string,
  amountUsd: number
): Promise<SendPlan> {
  return apiPost<SendPlan>(`/wallets/${walletId}/send/prepare`, { to, amount_usd: amountUsd }, token);
}

// Step 2: hand the browser-made signatures back for the relayer to submit + pay gas.
export function submitSend(
  token: string,
  walletId: number,
  amountUsd: number,
  submission: SendSubmission
): Promise<SendResult> {
  return apiPost<SendResult>(
    `/wallets/${walletId}/send/submit`,
    { amount_usd: amountUsd, ...submission },
    token
  );
}
