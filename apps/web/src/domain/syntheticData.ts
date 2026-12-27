import type { NetworkKind } from './address';

export type TransactionDirection = 'received' | 'sent' | 'activity';

export type TransactionStatus = 'confirmed' | 'pending';

export type SyntheticTransaction = Readonly<{
  id: string;
  hash: string;
  network: NetworkKind;
  direction: TransactionDirection;
  kindLabel: string;
  amount: string;
  symbol: string;
  fee: string;
  timestampIso: string;
  timestampUtc: string;
  status: TransactionStatus;
  from: string;
  to: string;
  blockNumber: number;
  summary: string;
}>;

export type SyntheticAccountRecord = Readonly<{
  address: string;
  label: string;
  network: NetworkKind;
  transactions: readonly SyntheticTransaction[];
}>;

const TEZOS_SAMPLE_ACCOUNT: SyntheticAccountRecord = {
  address: 'tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcjb',
  label: 'Tezos sample (4 transactions)',
  network: 'tezos',
  transactions: [
    {
      id: 'tx-tz-04',
      hash: 'op3z1yXwVu9tS7rQ5pN3nM1kK9jH7hG5fE3dC1bA9zY7xW5vU3t',
      network: 'tezos',
      direction: 'sent',
      kindLabel: 'Sent',
      amount: '-3.250000',
      symbol: 'XTZ',
      fee: '0.000405 XTZ',
      timestampIso: '2026-12-27T10:18Z',
      timestampUtc: '2026-12-27 10:18 UTC',
      status: 'pending',
      from: 'tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcjb',
      to: 'tz1aSkwEot3L2kmUvcoxzjMomb9mvBNuzFK6',
      blockNumber: 7_418_390,
      summary: 'Synthetic pending transfer awaiting block finality.'
    },
    {
      id: 'tx-tz-01',
      hash: 'oo7x9kLmPq2vR5sT8wY1zB4nC6dF3gH2jK2mN5pQ8rS1tU4vW7x',
      network: 'tezos',
      direction: 'received',
      kindLabel: 'Received',
      amount: '+42.500000',
      symbol: 'XTZ',
      fee: '0.000412 XTZ',
      timestampIso: '2026-12-27T09:42Z',
      timestampUtc: '2026-12-27 09:42 UTC',
      status: 'confirmed',
      from: 'tz1aSkwEot3L2kmUvcoxzjMomb9mvBNuzFK6',
      to: 'tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcjb',
      blockNumber: 7_418_220,
      summary: 'Synthetic incoming native transfer.'
    },
    {
      id: 'tx-tz-02',
      hash: 'op9a2bCdEf4gH6iJ8kL2mN2oP4qR6sT8uV2wX2yZ4aB6cD8eF2g',
      network: 'tezos',
      direction: 'sent',
      kindLabel: 'Sent',
      amount: '-12.000000',
      symbol: 'XTZ',
      fee: '0.000398 XTZ',
      timestampIso: '2026-12-26T18:15Z',
      timestampUtc: '2026-12-26 18:15 UTC',
      status: 'confirmed',
      from: 'tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcjb',
      to: 'tz1burnburnburnburnburnburnburjAYjjX',
      blockNumber: 7_412_905,
      summary: 'Synthetic outgoing native transfer.'
    },
    {
      id: 'tx-tz-03',
      hash: 'on5c7dEfGh9iJ1kL3mN5oP7qR9sT1uV3wX5yZ7aB9cD1eF3gH5i',
      network: 'tezos',
      direction: 'activity',
      kindLabel: 'Delegation',
      amount: '0.000000',
      symbol: 'XTZ',
      fee: '0.000350 XTZ',
      timestampIso: '2026-12-24T11:04Z',
      timestampUtc: '2026-12-24 11:04 UTC',
      status: 'confirmed',
      from: 'tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcjb',
      to: 'tz1gjaF81ZRRvdzjobyfVNsAeSC6PScjfQwN',
      blockNumber: 7_391_040,
      summary: 'Synthetic baker delegation update (read-only fixture).'
    }
  ]
};

const EMPTY_SAMPLE_ACCOUNT: SyntheticAccountRecord = {
  address: 'tz1Ke2h7sDdakHJQh8WX4Z372du1KChsksyU',
  label: 'Empty address sample (0 transactions)',
  network: 'tezos',
  transactions: []
};

export const SYNTHETIC_ACCOUNTS: readonly SyntheticAccountRecord[] = [
  TEZOS_SAMPLE_ACCOUNT,
  {
    address: '0x71C7656EC7ab88b098defB751B7401B5f6d8976F',
    label: 'Ethereum / Base sample (2 transactions)',
    network: 'ethereum',
    transactions: [
      {
        id: 'tx-eth-01',
        hash: '0x8d5f9a3e2c1b0a9f8e7d6c5b4a3f2e1d0c9b8a7f6e5d4c3b2a1f0e9d8c7b6a5f',
        network: 'ethereum',
        direction: 'received',
        kindLabel: 'Received',
        amount: '+0.4500',
        symbol: 'ETH',
        fee: '0.00031 ETH',
        timestampIso: '2026-12-27T08:10Z',
        timestampUtc: '2026-12-27 08:10 UTC',
        status: 'confirmed',
        from: '0x2546BcD3c84621e976D8185a91A922aE77ECEc30',
        to: '0x71C7656EC7ab88b098defB751B7401B5f6d8976F',
        blockNumber: 21_490_112,
        summary: 'Synthetic incoming ETH transfer.'
      },
      {
        id: 'tx-eth-02',
        hash: '0x3a2b1c0d9e8f7a6b5c4d3e2f1a0b9c8d7e6f5a4b3c2d1e0f9a8b7c6d5e4f3a2b',
        network: 'ethereum',
        direction: 'sent',
        kindLabel: 'Sent',
        amount: '-0.0800',
        symbol: 'ETH',
        fee: '0.00028 ETH',
        timestampIso: '2026-12-25T14:27Z',
        timestampUtc: '2026-12-25 14:27 UTC',
        status: 'confirmed',
        from: '0x71C7656EC7ab88b098defB751B7401B5f6d8976F',
        to: '0x90F8bf6A479f320ead074411a4B0e7944Ea8c9C1',
        blockNumber: 21_484_305,
        summary: 'Synthetic outgoing ETH transfer.'
      }
    ]
  },
  EMPTY_SAMPLE_ACCOUNT
];

export const DEFAULT_SYNTHETIC_ACCOUNT: SyntheticAccountRecord = TEZOS_SAMPLE_ACCOUNT;
export const EMPTY_SYNTHETIC_ACCOUNT: SyntheticAccountRecord = EMPTY_SAMPLE_ACCOUNT;

function addressesMatch(candidate: string, query: string, network: NetworkKind): boolean {
  if (network === 'ethereum' || network === 'base') {
    return candidate.toLowerCase() === query.toLowerCase();
  }
  return candidate === query;
}

export function lookupSyntheticAccount(
  address: string,
  network: NetworkKind
): SyntheticAccountRecord {
  const exact = SYNTHETIC_ACCOUNTS.find(
    (account) => account.network === network && addressesMatch(account.address, address, network)
  );
  if (exact !== undefined) {
    return exact;
  }

  return {
    address,
    label: 'Custom public address (synthetic)',
    network,
    transactions: []
  };
}
