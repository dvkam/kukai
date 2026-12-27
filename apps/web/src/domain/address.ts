export type NetworkKind = 'tezos' | 'ethereum' | 'base' | 'solana';

export type AddressValidationResult =
  | Readonly<{
      valid: true;
      normalized: string;
      network: NetworkKind;
    }>
  | Readonly<{
      valid: false;
      reason: string;
    }>;

const TEZOS_ADDRESS_PATTERN = /^(tz[1-5]|KT1)[1-9A-HJ-NP-Za-km-z]{33}$/;
const EVM_ADDRESS_PATTERN = /^0x[0-9a-fA-F]{40}$/;
const SOLANA_ADDRESS_PATTERN = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;

export function validatePublicAddress(rawInput: string): AddressValidationResult {
  const trimmed = rawInput.trim();
  if (trimmed.length === 0) {
    return {
      valid: false,
      reason: 'Enter a public address to inspect synthetic history.'
    };
  }

  if (TEZOS_ADDRESS_PATTERN.test(trimmed)) {
    return { valid: true, normalized: trimmed, network: 'tezos' };
  }

  if (EVM_ADDRESS_PATTERN.test(trimmed)) {
    return { valid: true, normalized: trimmed, network: 'ethereum' };
  }

  if (SOLANA_ADDRESS_PATTERN.test(trimmed)) {
    return { valid: true, normalized: trimmed, network: 'solana' };
  }

  return {
    valid: false,
    reason:
      'Unrecognized public address format. Use a Tezos (tz1-tz5/KT1), EVM (0x...), or Solana base58 address.'
  };
}

const NETWORK_LABELS: Readonly<Record<NetworkKind, string>> = {
  tezos: 'Tezos (synthetic)',
  ethereum: 'Ethereum (synthetic)',
  base: 'Base (synthetic)',
  solana: 'Solana (synthetic)'
};

export function formatNetworkLabel(network: NetworkKind): string {
  return NETWORK_LABELS[network];
}

export function abbreviateAddress(address: string): string {
  if (address.length <= 16) {
    return address;
  }
  return `${address.slice(0, 8)}...${address.slice(-6)}`;
}
