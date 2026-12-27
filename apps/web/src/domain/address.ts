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
const BASE58_ALPHABET = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz';
const SOLANA_PUBLIC_KEY_BYTE_LENGTH = 32;

function decodeBase58ByteLength(value: string): number | null {
  if (value.length === 0) {
    return null;
  }

  let leadingZeroBytes = 0;
  while (leadingZeroBytes < value.length && value[leadingZeroBytes] === '1') {
    leadingZeroBytes += 1;
  }

  const bytes: number[] = [];
  for (let index = leadingZeroBytes; index < value.length; index += 1) {
    const char = value[index];
    if (char === undefined) {
      return null;
    }
    const digit = BASE58_ALPHABET.indexOf(char);
    if (digit === -1) {
      return null;
    }

    let carry = digit;
    for (let byteIndex = 0; byteIndex < bytes.length; byteIndex += 1) {
      const current = bytes[byteIndex] ?? 0;
      const next = current * 58 + carry;
      bytes[byteIndex] = next & 0xff;
      carry = next >> 8;
    }
    while (carry > 0) {
      bytes.push(carry & 0xff);
      carry >>= 8;
    }
  }

  return leadingZeroBytes + bytes.length;
}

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

  if (
    trimmed.length >= 32 &&
    trimmed.length <= 44 &&
    decodeBase58ByteLength(trimmed) === SOLANA_PUBLIC_KEY_BYTE_LENGTH
  ) {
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
  ethereum: 'Ethereum / Base (synthetic)',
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
