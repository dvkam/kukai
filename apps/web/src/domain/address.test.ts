import { describe, expect, it } from 'vitest';
import { abbreviateAddress, formatNetworkLabel, validatePublicAddress } from './address';
import {
  DEFAULT_SYNTHETIC_ACCOUNT,
  SYNTHETIC_ACCOUNTS,
  lookupSyntheticAccount
} from './syntheticData';

const VALID_TEZOS_BASE58_HASH = /^o[nop][1-9A-HJ-NP-Za-km-z]{49}$/;

describe('validatePublicAddress', () => {
  it('accepts valid Tezos (tz1-tz5, KT1), EVM, and Solana public addresses', () => {
    const tezosCases = [
      'tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcjb',
      'tz2TSvNTh2epDMhZHrw73nV9piBX7kLZ9K9m',
      'tz3WXYtyDUNL91qfiCJtVUX746QpNv5i5ve5',
      'tz4F2fxv7s8y5gR2w1A3bC4dE5fG6hJ7kL8m',
      'tz5A1b2C3d4E5f6G7h8J9kLmNpQrStUvWxYz',
      'KT1PWx2mnDueood7fEmfbBDKx1D9BAnnXitn'
    ];

    for (const address of tezosCases) {
      expect(validatePublicAddress(address)).toEqual({
        valid: true,
        normalized: address,
        network: 'tezos'
      });
    }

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

  it('rejects empty, malformed, wrong-length, and non-base58 addresses', () => {
    expect(validatePublicAddress('   ')).toEqual({
      valid: false,
      reason: 'Enter a public address to inspect synthetic history.'
    });

    const invalidCases = [
      'not-an-address',
      // 35-char truncated Tezos (26 decoded bytes) must not match Solana
      'tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcj',
      // 37-char overlong Tezos
      'tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcjbb',
      // Invalid Tezos prefix tz6
      'tz6VSUr8wwNhLAzempoch5d6hLRiTh8Cjcjb',
      // Forbidden Base58 characters (0, O, I, l)
      'tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcj0',
      'tz1VSUr8wwNhLAzempoch5d6hLRiTh8CjcjO',
      'tz1VSUr8wwNhLAzempoch5d6hLRiTh8CjcjI',
      'tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcjl',
      // Wrong-length EVM addresses (41 and 43 chars)
      '0x71C7656EC7ab88b098defB751B7401B5f6d8976',
      '0x71C7656EC7ab88b098defB751B7401B5f6d8976FF',
      // 31-byte and 33-byte Base58 values must not match Solana (32 bytes)
      '1'.repeat(31),
      '1'.repeat(33)
    ];

    for (const candidate of invalidCases) {
      expect(validatePublicAddress(candidate)).toEqual({
        valid: false,
        reason:
          'Unrecognized public address format. Use a Tezos (tz1-tz5/KT1), EVM (0x...), or Solana base58 address.'
      });
    }
  });
});

describe('synthetic account lookup and fixture invariants', () => {
  it('returns fixture transactions for known synthetic accounts and empty history for unknown ones', () => {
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

  it('orders sample transactions newest-first with valid ISO timestamps and valid Tezos Base58 hashes', () => {
    const allTransactions = SYNTHETIC_ACCOUNTS.flatMap((account) => account.transactions);
    expect(
      allTransactions.every((tx) => /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z$/.test(tx.timestampIso))
    ).toBe(true);

    const tezosTransactions = allTransactions.filter((tx) => tx.network === 'tezos');
    expect(tezosTransactions.every((tx) => VALID_TEZOS_BASE58_HASH.test(tx.hash))).toBe(true);

    const allAccountsSorted = SYNTHETIC_ACCOUNTS.every((account) =>
      account.transactions
        .slice(1)
        .every((tx, index) => (account.transactions[index]?.timestampIso ?? '') >= tx.timestampIso)
    );
    expect(allAccountsSorted).toBe(true);
  });

  it('abbreviates long addresses and labels networks as synthetic', () => {
    expect(abbreviateAddress('tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcjb')).toBe('tz1VSUr8...8Cjcjb');
    expect(abbreviateAddress('short')).toBe('short');
    expect(formatNetworkLabel('tezos')).toBe('Tezos (synthetic)');
    expect(formatNetworkLabel('ethereum')).toBe('Ethereum / Base (synthetic)');
    expect(formatNetworkLabel('base')).toBe('Base (synthetic)');
  });
});
