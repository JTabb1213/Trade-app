// deposit.ts — Deposit: gaslessly on-ramp Arbitrum USDC ONTO a wallet's own HL account (bridge_relay).
// Browser-signed: /deposit/prepare returns what the browser needs to sign the EIP-2612 permits itself
// (keystore/deposit.ts), then /deposit/submit relays those signatures on-chain. The owner key never leaves
// the browser. Backend: routes/deposit.py.
import { apiPost } from './client';
import type { DepositPlan, DepositSubmission } from '../keystore/deposit';

export type DepositResult = {
  address: string;
  total_usd: number;
  fee_usd: number;
  deposited_usd: number;
  first_deposit: boolean;
  setup_tx: string | null;
  bridge_tx: string;
};

// Step 1: server reads chain state (nonce, DOMAIN_SEPARATOR, fee split, whether one-time setup is needed).
export function prepareDeposit(token: string, walletId: number, amountUsd: number): Promise<DepositPlan> {
  return apiPost<DepositPlan>(`/wallets/${walletId}/deposit/prepare`, { amount_usd: amountUsd }, token);
}

// Step 2: hand the browser-made signatures back for the relayer to submit + pay gas.
export function submitDeposit(
  token: string,
  walletId: number,
  amountUsd: number,
  submission: DepositSubmission
): Promise<DepositResult> {
  return apiPost<DepositResult>(
    `/wallets/${walletId}/deposit/submit`,
    { amount_usd: amountUsd, ...submission },
    token
  );
}
