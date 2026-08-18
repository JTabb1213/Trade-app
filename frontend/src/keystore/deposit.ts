// deposit.ts — the "custom 10%": EIP-2612 permit signing for the bridge_relay deposit, ported to the
// browser so the owner key never reaches the server (the rest of the deposit — reading chain state, paying
// gas, submitting — stays server-side; only the SIGNATURES cross the wire). This mirrors, byte-for-byte,
// the server's bridge_relay/relayer/permits.py::build_permit_digest, which is itself kept in lockstep with
// the Foundry fork test — so a signature that verifies there verifies here.
//
// Security: the browser builds each permit digest from spender+value IT controls (the known relay/Bridge2
// addresses below + the user's amount), taking only the non-sensitive nonce + DOMAIN_SEPARATOR from the
// server. A wrong nonce/domain just yields an unusable signature — it can't redirect funds — while a
// tampered spender/value would need the owner key the server never has. We also assert the server's
// returned addresses match these constants before signing (defense in depth).

import { concat, encodeAbiParameters, keccak256, parseAbiParameters, toBytes, type Hex } from 'viem';
import { privateKeyToAccount, sign } from 'viem/accounts';
import { normKey } from './hl';

// Arbitrum mainnet, public constants (see bridge_relay/relayer/config.json).
const USDC_ARBITRUM: Hex = '0xaf88d065e77c8cC2239327C5EDb3A432268e5831';
const RELAY_CONTRACT: Hex = '0xAfA7849B85f1994FFF500B394BF0FD707C1b79b1'; // spender of the standing-skim permit
const BRIDGE2: Hex = '0x2Df1c51E09aECF9cacB7bc98cB1742757f163dF7'; // spender of the bridge permit

const PERMIT_PARAMS = parseAbiParameters(
  'bytes32 typehash, address owner, address spender, uint256 value, uint256 nonce, uint256 deadline'
);

const PERMIT_TYPEHASH = keccak256(
  toBytes('Permit(address owner,address spender,uint256 value,uint256 nonce,uint256 deadline)')
);

// What the server's /deposit/prepare returns (all big integers as decimal strings — JSON-safe).
export type DepositPlan = {
  address: string;
  domain_separator: Hex;
  deadline: string;
  need_setup: boolean;
  nonce_setup: string;
  nonce_bridge: string;
  bulk_raw: string;
  max_uint256: string;
  relay_address: string;
  bridge2_address: string;
  usdc_address: string;
  fee_usd: number;
  deposited_usd: number;
};

export type PermitSig = { r: Hex; s: Hex; v: number };

// What we POST to /deposit/submit — just the signatures + the deadline/need_setup the server needs to relay.
export type DepositSubmission = {
  deadline: number;
  need_setup: boolean;
  setup_sig: PermitSig | null;
  bridge_sig: PermitSig;
};

function assertSameAddr(got: string, want: string, label: string): void {
  if (got.toLowerCase() !== want.toLowerCase()) {
    throw new Error(`refusing to sign: server's ${label} address (${got}) doesn't match the known one`);
  }
}

// The exact EIP-2612 digest permits.py builds: keccak256(0x1901 ‖ DOMAIN_SEPARATOR ‖ keccak256(structHash)).
function permitDigest(
  domainSeparator: Hex,
  owner: Hex,
  spender: Hex,
  value: bigint,
  nonce: bigint,
  deadline: bigint
): Hex {
  const structHash = keccak256(
    encodeAbiParameters(PERMIT_PARAMS, [PERMIT_TYPEHASH, owner, spender, value, nonce, deadline])
  );
  return keccak256(concat(['0x1901', domainSeparator, structHash]));
}

async function signPermit(
  privateKey: Hex,
  domainSeparator: Hex,
  owner: Hex,
  spender: Hex,
  value: bigint,
  nonce: bigint,
  deadline: bigint
): Promise<PermitSig> {
  const digest = permitDigest(domainSeparator, owner, spender, value, nonce, deadline);
  const sig = await sign({ hash: digest, privateKey });
  // Normalize to a 27/28 recovery id from whichever field viem populated (yParity 0/1, or legacy v).
  const yParity = sig.yParity ?? (sig.v !== undefined ? Number(sig.v) - 27 : 0);
  return { r: sig.r, s: sig.s, v: 27 + yParity };
}

// Sign the deposit permits for `plan` with the in-memory owner `ownerKey`. Produces the bridge permit and,
// on a wallet's first-ever deposit, the one-time standing-skim-allowance permit too.
export async function signDepositPermits(ownerKey: string, plan: DepositPlan): Promise<DepositSubmission> {
  assertSameAddr(plan.usdc_address, USDC_ARBITRUM, 'USDC');
  assertSameAddr(plan.relay_address, RELAY_CONTRACT, 'relay');
  assertSameAddr(plan.bridge2_address, BRIDGE2, 'Bridge2');

  const privateKey = normKey(ownerKey);
  const owner = privateKeyToAccount(privateKey).address;
  const domainSeparator = plan.domain_separator;
  const deadline = BigInt(plan.deadline);

  const setup_sig = plan.need_setup
    ? await signPermit(
        privateKey,
        domainSeparator,
        owner,
        RELAY_CONTRACT,
        BigInt(plan.max_uint256), // unlimited standing skim allowance — one-time-ever setup
        BigInt(plan.nonce_setup),
        deadline
      )
    : null;

  const bridge_sig = await signPermit(
    privateKey,
    domainSeparator,
    owner,
    BRIDGE2,
    BigInt(plan.bulk_raw),
    BigInt(plan.nonce_bridge),
    deadline
  );

  return { deadline: Number(plan.deadline), need_setup: plan.need_setup, setup_sig, bridge_sig };
}
