// send.ts — EIP-3009 TransferWithAuthorization signing for the gasless on-chain USDC send, ported to the
// browser so the owner key never reaches the server (only the SIGNATURES cross the wire; the relayer submits
// them and pays the gas). Same "custom 10%" as keystore/deposit.ts: each digest is built BY HAND from USDC's
// on-chain DOMAIN_SEPARATOR (from /send/prepare), matching the FiatToken EIP-3009 standard the backend relays
// against — so a signature built here verifies on-chain exactly.
//
// The send skims a small fee, so there are TWO authorizations: one paying the recipient (amount − fee) and
// one paying the BRIDGE CONTRACT the fee. Both are signed here with the in-memory owner key (one click). We
// re-check the server's plan before signing (known USDC token, known fee sink + a bounded fee, the recipient
// + total the USER entered, and that this wallet's key controls the sender) — the server can't redirect
// funds or inflate the fee, and forging anything would need the owner key the server never has.

import { concat, encodeAbiParameters, getAddress, keccak256, parseAbiParameters, toBytes, type Hex } from 'viem';
import { privateKeyToAccount, sign } from 'viem/accounts';
import { normKey } from './hl';

// Arbitrum mainnet native USDC (Circle FiatTokenV2_2) + the bridge contract (the only allowed fee sink).
const USDC_ARBITRUM: Hex = '0xaf88d065e77c8cC2239327C5EDb3A432268e5831';
const BRIDGE_CONTRACT: Hex = '0xAfA7849B85f1994FFF500B394BF0FD707C1b79b1';
const MAX_FEE_RAW = 1_000_000n; // sanity bound on the fee: never sign away more than $1.00 as "fee"

const AUTH_PARAMS = parseAbiParameters(
  'bytes32 typehash, address from, address to, uint256 value, uint256 validAfter, uint256 validBefore, bytes32 nonce'
);

const AUTH_TYPEHASH = keccak256(
  toBytes(
    'TransferWithAuthorization(address from,address to,uint256 value,uint256 validAfter,uint256 validBefore,bytes32 nonce)'
  )
);

// What /send/prepare returns (big integers as decimal strings, nonces as 0x-hex bytes32 — all JSON-safe).
export type SendPlan = {
  from: string;
  to: string;
  recipient_value_raw: string;
  fee_value_raw: string;
  fee_recipient: string;
  valid_after: string;
  valid_before: string;
  nonce_recipient: Hex;
  nonce_fee: Hex;
  domain: { name: string; version: string; chainId: number; verifyingContract: string };
  domain_separator: Hex;
  usdc_address: string;
  amount_usd: number; // total debited
  fee_usd: number;
  sent_usd: number; // recipient receives
};

export type AuthSig = { r: Hex; s: Hex; v: number };

// What we POST to /send/submit — both signatures + the window/nonces/recipient the server needs to relay.
export type SendSubmission = {
  to: string;
  valid_after: number;
  valid_before: number;
  nonce_recipient: Hex;
  nonce_fee: Hex;
  sig_recipient: AuthSig;
  sig_fee: AuthSig;
};

// ---- recipient input guard -------------------------------------------------------------------------------
// Reject anything that isn't a proper EIP-55 CHECKSUMMED address, so a typo can't slip through silently. A
// mixed-case address carries a checksum we validate (a typo flips a byte → checksum fails). An all-lowercase
// (or all-uppercase) address has NO checksum, so a typo would be undetectable — we require the checksummed
// form instead (every wallet/explorer shows it). Returns the canonical checksummed address on success.
export function validateRecipient(input: string): { ok: true; address: Hex } | { ok: false; error: string } {
  const s = input.trim();
  if (!/^0x[0-9a-fA-F]{40}$/.test(s)) {
    return { ok: false, error: 'Enter a valid 0x… address (40 hex characters).' };
  }
  const hex = s.slice(2);
  if (hex === hex.toLowerCase() || hex === hex.toUpperCase()) {
    return {
      ok: false,
      error:
        'Paste the checksummed address (mixed upper/lowercase). An all-lowercase address has no built-in ' +
        'typo check — copy it from your wallet or explorer, which show the checksummed form.',
    };
  }
  try {
    return { ok: true, address: getAddress(s) }; // throws if the EIP-55 checksum is wrong (a typo)
  } catch {
    return { ok: false, error: 'This address’s checksum doesn’t match — likely a typo. Double-check it.' };
  }
}

// The exact EIP-3009 digest: keccak256(0x1901 ‖ DOMAIN_SEPARATOR ‖ keccak256(structHash)).
function authDigest(
  domainSeparator: Hex,
  from: Hex,
  to: Hex,
  value: bigint,
  validAfter: bigint,
  validBefore: bigint,
  nonce: Hex
): Hex {
  const structHash = keccak256(
    encodeAbiParameters(AUTH_PARAMS, [AUTH_TYPEHASH, from, to, value, validAfter, validBefore, nonce])
  );
  return keccak256(concat(['0x1901', domainSeparator, structHash]));
}

async function signAuth(
  privateKey: Hex,
  domainSeparator: Hex,
  from: Hex,
  to: Hex,
  value: bigint,
  validAfter: bigint,
  validBefore: bigint,
  nonce: Hex
): Promise<AuthSig> {
  const sig = await sign({ hash: authDigest(domainSeparator, from, to, value, validAfter, validBefore, nonce), privateKey });
  const yParity = sig.yParity ?? (sig.v !== undefined ? Number(sig.v) - 27 : 0);
  return { r: sig.r, s: sig.s, v: 27 + yParity };
}

// Sign BOTH authorizations for `plan` with the in-memory owner key. `expectedTo`/`expectedAmountUsd` are what
// the USER typed — re-verified against the server's plan before signing (defense in depth).
export async function signSendAuthorizations(
  ownerKey: string,
  plan: SendPlan,
  expectedTo: string,
  expectedAmountUsd: number
): Promise<SendSubmission> {
  if (plan.usdc_address.toLowerCase() !== USDC_ARBITRUM.toLowerCase()) {
    throw new Error("refusing to sign: server's USDC address doesn't match the known one");
  }
  if (getAddress(plan.fee_recipient) !== getAddress(BRIDGE_CONTRACT)) {
    throw new Error("refusing to sign: the fee destination isn't the known bridge contract");
  }
  if (BigInt(plan.fee_value_raw) > MAX_FEE_RAW) {
    throw new Error('refusing to sign: the fee is unexpectedly large');
  }
  if (getAddress(plan.to) !== getAddress(expectedTo)) {
    throw new Error('refusing to sign: the recipient changed — please retry the send');
  }
  if (Math.abs(plan.amount_usd - expectedAmountUsd) > 0.005) {
    throw new Error('refusing to sign: the amount changed — please retry the send');
  }

  const privateKey = normKey(ownerKey);
  const from = privateKeyToAccount(privateKey).address;
  if (getAddress(from) !== getAddress(plan.from)) {
    throw new Error("this wallet's key doesn't control the sending address");
  }

  const validAfter = BigInt(plan.valid_after);
  const validBefore = BigInt(plan.valid_before);
  const sig_recipient = await signAuth(
    privateKey, plan.domain_separator, from, getAddress(plan.to), BigInt(plan.recipient_value_raw),
    validAfter, validBefore, plan.nonce_recipient
  );
  const sig_fee = await signAuth(
    privateKey, plan.domain_separator, from, getAddress(plan.fee_recipient), BigInt(plan.fee_value_raw),
    validAfter, validBefore, plan.nonce_fee
  );

  return {
    to: plan.to,
    valid_after: Number(plan.valid_after),
    valid_before: Number(plan.valid_before),
    nonce_recipient: plan.nonce_recipient,
    nonce_fee: plan.nonce_fee,
    sig_recipient,
    sig_fee,
  };
}
