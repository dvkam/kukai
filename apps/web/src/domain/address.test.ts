import { describe, expect, it } from 'vitest';
import { abbreviateAddress, formatNetworkLabel, validatePublicAddress } from './address';
import { DEFAULT_SYNTHETIC_ACCOUNT, lookupSyntheticAccount } from './syntheticData';

describe('validatePublicAddress', () => {
  it('accepts valid Tezos, EVM, and Solana public addresses', () => {
    expect(validatePublicAddress('tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcjb')).toEqual({
      valid: true,
      normalized: 'tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcjb',
      network: 'tezos'
    });

    expect(validatePublicAddress('  0x71C7656EC7ab88b098defB751B7401B5f6d8976F  ')).toEqual({
      valid: true,
      normalized: '0x71C7656EC7ab88b098defB751B7401B5f6d8976F',
      network: 'ethereum'
    });

    expect(validatePublicAddress('So11111111111111111111111111111111111111112')).toEqual({
      valid: true,
      normalized: 'So11111111111111111111111111111111111111112',
      network: 'solana'
    });
  });

  it('rejects empty and malformed addresses with clear reasons', () => {
    expect(validatePublicAddress('   ')).toEqual({
      valid: false,
      reason: 'Enter a public address to inspect synthetic history.'
    });

    expect(validatePublicAddress('not-an-address')).toEqual({
      valid: false,
      reason:
        'Unrecognized public address format. Use a Tezos (tz1-tz5/KT1), EVM (0x...), or Solana base58 address.'
    });

    // Truncated Tezos address (35 chars, decodes to 26 bytes) must not match Solana (32 bytes).
    expect(validatePublicAddress('tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcj')).toEqual({
      valid: false,
      reason:
        'Unrecognized public address format. Use a Tezos (tz1-tz5/KT1), EVM (0x...), or Solana base58 address.'
    });
  });
});

describe('synthetic account lookup and formatting', () => {
  it('returns the fixture transactions for known synthetic accounts and empty history for unknown ones', () => {
    const known = lookupSyntheticAccount(DEFAULT_SYNTHETIC_ACCOUNT.address, 'tezos');
    expect(known.transactions.length).toBe(4);

    const unknown = lookupSyntheticAccount('tz1gjaF81ZRRvdzjobyfVNsAeSC6PScjfQwN', 'tezos');
    expect(unknown.transactions).toEqual([]);

    // Base58 Tezos addresses are case-sensitive: changing the final 'b' to 'B' must not match.
    const wrongCaseTezos = lookupSyntheticAccount('tz1VSUr8wwNhLAzempoch5d6hLRiTh8CjcjB', 'tezos');
    expect(wrongCaseTezos.address).toBe('tz1VSUr8wwNhLAzempoch5d6hLRiTh8CjcjB');
    expect(wrongCaseTezos.transactions).toEqual([]);

    // EVM hex addresses are case-insensitive.
    const lowercaseEvm = lookupSyntheticAccount(
      '0x71c7656ec7ab88b098defb751b7401b5f6d8976f',
      'ethereum'
    );
    expect(lowercaseEvm.transactions.length).toBe(2);
  });

  it('abbreviates long addresses and labels networks as synthetic', () => {
    expect(abbreviateAddress('tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcjb')).toBe('tz1VSUr8...8Cjcjb');
    expect(abbreviateAddress('short')).toBe('short');
    expect(formatNetworkLabel('tezos')).toBe('Tezos (synthetic)');
    expect(formatNetworkLabel('base')).toBe('Base (synthetic)');
  });
});
