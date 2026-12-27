import BigNumber from 'bignumber.js';
import { Injectable } from '@angular/core';
import { CONSTANTS } from '../../../../environments/environment';
import { Indexer } from '../indexer.service';
import * as cryptob from 'crypto-browserify';
import { WalletObject, Activity, OpStatus, Token } from '../../wallet/wallet';
import { TezosToolkit } from '@taquito/taquito';
import { Tzip12Module, tzip12 } from '@taquito/tzip12';
import { TezosStorageHandler } from '@taquito/tzip16';
import { Handler, IpfsHttpHandler, MetadataProvider } from '@taquito/tzip16';
import { SubjectService } from '../../subject/subject.service';
import { IPFS_GATEWAY } from '../../../libraries/ipfs';
import Big from 'big.js';

interface TokenMetadata {
  name: string;
  tokenType: 'FA2' | 'FA1.2';
  decimals: number;
  symbol?: string;
  description?: string;
  artifactUri?: string;
  displayUri?: string;
  thumbnailUri?: string;
  category?: string;
  isTransferable?: boolean;
  shouldPreferSymbol?: boolean;
  isBooleanAmount?: boolean;
  series?: string;
  ttl?: number;
  mintingTool: string;
}

interface TokenBalanceSyncRow {
  key: string;
  tokenId: string;
  contract: string;
  tokenItemId: string;
  balance: string;
  entrypoint: string | null;
  standard?: string;
}

interface CachedActivityNativeOp {
  id: number;
  level: number;
  type: string;
  status: string;
  block: string;
  hash: string;
  counter: number;
  timestamp: string;
  sender: any;
  target: any;
  newDelegate: any;
  originatedContract: any;
  baker: any;
  action: string;
  amount: any;
  contractBalance: any;
  entrypoint: string;
  hasInternals: boolean;
}

interface CachedActivityTokenTransfer {
  id: number;
  level: number;
  contract: string;
  tokenItemId: string;
  fromAddress: string;
  toAddress: string;
  transactionId: number | null;
  amount: any;
  timestamp: string;
  hash?: string;
  block?: string;
}

interface ActivitySyncState {
  opCursor: number;
  transferCursor: number;
  ops: CachedActivityNativeOp[];
  transfers: CachedActivityTokenTransfer[];
  hadFullOps: boolean;
  hadFullTransfers: boolean;
  pollsSinceFull: number;
}

interface TokenBalanceSyncState {
  cursor: number;
  rows: Map<string, TokenBalanceSyncRow>;
  pollsSinceFull: number;
  tokenBalancesCount: number;
  tokenTransfersCount: number;
  pendingTokenTransfersCount: number | null;
  pendingTokenTransfersLevel: number | null;
  provisionalRows: Map<string, number>;
}

interface TokenBalanceAccountContext {
  tzktLevel: number | null;
  activeTokensCount?: number;
  tokenBalancesCount?: number;
  tokenTransfersCount?: number;
}

interface TzktRecordsResponse {
  records: any[];
  tzktLevel: number | null;
}

export const TOKEN_METADATA_JSON_FIELDS = [
  'name',
  'symbol',
  'Symbol',
  'decimals',
  'description',
  'artifactUri',
  'displayUri',
  'thumbnailUri',
  'isTransferable',
  'shouldPreferSymbol',
  'isBooleanAmount',
  'series',
  'Series',
  'ttl',
  'mintingTool',
  'formats',
  'icon',
  'tokenCategory',
  'artifact_uri',
  'display_uri',
  'thumbnail_uri',
  'is_transferable',
  'should_prefer_symbol',
  'is_boolean_amount',
  'minting_tool',
  'token_category'
];

function tokenMetadataValuesSelector(prefix: string): string {
  return TOKEN_METADATA_JSON_FIELDS.map((field) => `${prefix}.${field}`).join(',');
}

export enum MetadataSource {
  Any = 0,
  TzktOnly = 1,
  TaquitoOnly = 2
}

@Injectable({
  providedIn: 'root'
})
export class TzktService implements Indexer {
  tokenBalanceCache = {};
  readonly TZKT_TOKEN_QUERY_SIZE: number = 10000;
  private readonly TOKEN_BALANCE_FIELDS = 'balance,token.contract.address,token.tokenId,token.standard,entrypoint';
  private readonly TOKEN_BALANCE_KEYSET_FIELDS = `id,${this.TOKEN_BALANCE_FIELDS}`;
  private readonly TOKEN_BALANCE_DELTA_FIELDS = `id,${this.TOKEN_BALANCE_FIELDS},lastLevel`;
  private readonly PORTFOLIO_METADATA_FIELDS = `token.contract.address,token.tokenId,token.standard,${tokenMetadataValuesSelector('token.metadata')}`;
  private readonly TOKEN_METADATA_TIMEOUT_MS = 10000;
  private readonly PORTFOLIO_METADATA_TIMEOUT_MS = 30000;
  private readonly portfolioReads = new Map<string, Promise<Map<string, any>>>();
  private readonly TOKEN_TRANSFER_FIELDS = 'id,level,token.contract.address,token.tokenId,from.address,to.address,transactionId,amount,timestamp';
  private readonly ACCOUNT_FIELDS = 'address,balance,counter,stakedBalance,unstakedBalance,delegate,activeTokensCount,tokenBalancesCount,tokenTransfersCount';
  private readonly TOKEN_SYNC_FINALITY_DEPTH = 5;
  private readonly TOKEN_FULL_RESYNC_POLLS = 20;
  private readonly ACTIVITY_WINDOW_SIZE = 20;
  private readonly ACTIVITY_FINALITY_DEPTH = 5;
  private readonly ACTIVITY_FULL_RESYNC_POLLS = 20;
  private readonly activityStates = new Map<string, ActivitySyncState>();
  private readonly activitySyncQueues = new Map<string, Promise<void>>();
  private activitySyncGeneration = 0;
  private readonly tokenBalanceStates = new Map<string, TokenBalanceSyncState>();
  private readonly tokenBalanceSyncQueues = new Map<string, Promise<void>>();
  private tokenBalanceSyncGeneration = 0;
  Tezos: TezosToolkit;

  constructor(private subjectService: SubjectService) {
    this.Tezos = new TezosToolkit(CONSTANTS.NODE_URL[0]);
    const customHandlers = new Map<string, Handler>([
      ['ipfs', new IpfsHttpHandler(IPFS_GATEWAY)],
      ['tezos-storage', new TezosStorageHandler()]
    ]);
    const customMetadataProvider = new MetadataProvider(customHandlers);
    this.Tezos.addExtension(new Tzip12Module(customMetadataProvider));
    this.subjectService.logout.subscribe((loggingOut) => {
      if (loggingOut) {
        this.activitySyncGeneration++;
        this.activityStates.clear();
        this.activitySyncQueues.clear();
        this.tokenBalanceSyncGeneration++;
        this.tokenBalanceStates.clear();
        this.tokenBalanceSyncQueues.clear();
      }
    });
  }
  async getContractAddresses(pkh: string): Promise<any> {
    return fetch(`${CONSTANTS.API_URL}/accounts/${pkh}/contracts`)
      .then((response) => response.json())
      .then((data) => {
        return data
          .map((contract: any) => {
            return contract?.kind === 'delegator_contract' && contract?.balance ? contract.address : '';
          })
          .filter((address: string) => address.length);
      });
  }

  private async fetchRecords(url: string, signal?: AbortSignal): Promise<any[]> {
    const response = await fetch(url, { signal });
    return this.readRecords(response);
  }

  private async fetchRecordsWithMetadata(url: string, signal?: AbortSignal): Promise<TzktRecordsResponse> {
    const response = await fetch(url, { signal });
    const records = await this.readRecords(response);
    const rawLevel = response.headers.get('Tzkt-Level');
    const headerLevel = rawLevel?.trim() ? Number(rawLevel) : NaN;
    return { records, tzktLevel: Number.isInteger(headerLevel) && headerLevel > 0 ? headerLevel : null };
  }

  private async readRecords(response: Response): Promise<any[]> {
    if (!response.ok) {
      throw new Error(`Indexer request failed (${response.status})`);
    }
    const records = await response.json();
    if (!Array.isArray(records)) {
      throw new Error('Invalid indexer list response');
    }
    return records;
  }

  private activityInteger(value: any): number | null {
    if (typeof value !== 'number' && (typeof value !== 'string' || value.trim() === '')) {
      return null;
    }
    const parsed = Number(value);
    return Number.isSafeInteger(parsed) && parsed >= 0 ? parsed : null;
  }

  private selectedValues(fields: string): string {
    return `select.values=${encodeURIComponent(fields)}`;
  }

  private readAccountRow(row: any): any {
    if (!Array.isArray(row)) {
      return row;
    }
    const delegate = row[5];
    return {
      address: row[0],
      balance: row[1],
      counter: row[2],
      stakedBalance: row[3],
      unstakedBalance: row[4],
      delegate: delegate == null ? null : typeof delegate === 'string' ? { address: delegate } : delegate,
      activeTokensCount: row[6],
      tokenBalancesCount: row[7],
      tokenTransfersCount: row[8]
    };
  }

  private readTokenBalanceRow(row: any): any {
    if (!Array.isArray(row)) {
      return row;
    }
    const hasKeysetId = row.length >= 6;
    const isDeltaRow = row.length >= 7;
    return {
      id: hasKeysetId ? row[0] : undefined,
      balance: hasKeysetId ? row[1] : row[0],
      token: {
        contract: { address: hasKeysetId ? row[2] : row[1] },
        tokenId: hasKeysetId ? row[3] : row[2],
        standard: hasKeysetId ? row[4] : row[3]
      },
      entrypoint: hasKeysetId ? row[5] : row[4],
      lastLevel: isDeltaRow ? row[6] : undefined
    };
  }

  private readTokenTransferRow(row: any): any {
    if (!Array.isArray(row)) {
      return row;
    }
    return {
      id: row[0],
      level: row[1],
      token: {
        contract: { address: row[2] },
        tokenId: row[3]
      },
      from: row[4] == null ? undefined : { address: row[4] },
      to: row[5] == null ? undefined : { address: row[5] },
      transactionId: row[6],
      amount: row[7],
      timestamp: row[8]
    };
  }

  private readProjectedTokenMetadata(row: any[]): any {
    const metadata: any = {};
    for (let i = 0; i < TOKEN_METADATA_JSON_FIELDS.length; i++) {
      const value = row[i + 3];
      if (value !== null && value !== undefined) {
        metadata[TOKEN_METADATA_JSON_FIELDS[i]] = value;
      }
    }
    return Object.keys(metadata).length ? metadata : null;
  }

  private readTokenMetadataRow(row: any): any {
    if (!Array.isArray(row)) {
      return row;
    }
    return {
      contract: { address: row[0] },
      tokenId: row[1],
      standard: row[2],
      metadata: this.readProjectedTokenMetadata(row)
    };
  }

  async getHashAndBlockByIds(transactionIds: number[], signal?: AbortSignal): Promise<any> {
    if (!transactionIds?.length) {
      return {};
    }
    const transactions = await this.fetchRecords(
      `${CONSTANTS.API_URL}/operations/transactions?id.in=${transactionIds.join(',')}&${this.selectedValues('id,hash,block')}`,
      signal
    );
    const result = {};
    for (const row of transactions) {
      const transaction = Array.isArray(row) ? { id: row[0], hash: row[1], block: row[2] } : row;
      if (transaction?.id && transaction.hash && transaction.block) {
        result[`t${transaction.id}`] = { hash: transaction.hash, block: transaction.block };
      }
    }
    return result;
  }
  async accountInfo(address: string, knownTokenIds: string[], signal?: AbortSignal): Promise<any> {
    const unknownTokenIds = [];
    const accountResponse = await this.fetchRecordsWithMetadata(
      `${CONSTANTS.API_URL}/accounts?address=${address}&limit=1&${this.selectedValues(this.ACCOUNT_FIELDS)}`,
      signal
    );
    if (!accountResponse.records.length) {
      return { counter: '', tokens: [] };
    }
    const data = this.readAccountRow(accountResponse.records[0]);
    if (data?.address !== address) {
      throw new Error('Invalid indexer account response');
    }
    const tokenBalances = address.startsWith('tz')
      ? await this.getAllTokenBalances(address, signal, {
          tzktLevel: accountResponse.tzktLevel,
          activeTokensCount: data.activeTokensCount,
          tokenBalancesCount: data.tokenBalancesCount,
          tokenTransfersCount: data.tokenTransfersCount
        })
      : [];
    if (data) {
      if (tokenBalances?.length) {
        const knownIds = tokenBalances.length > 1 ? new Set(knownTokenIds) : null;
        for (const token of tokenBalances) {
          const isKnown = knownIds?.has(token.tokenId) ?? knownTokenIds.includes(token.tokenId);
          if (!isKnown) {
            unknownTokenIds.push(token.tokenId);
          }
        }
      }
      tokenBalances.sort(function (a: any, b: any) {
        if (a.tokenId < b.tokenId) {
          return -1;
        }
        if (a.tokenId > b.tokenId) {
          return 1;
        }
        return 0;
      });
      const payload: string =
        (data.balance ?? '') +
        (data.counter ?? '') +
        (tokenBalances ? JSON.stringify(tokenBalances) : '') +
        (data.stakedBalance ?? '') +
        (data.unstakedBalance ?? '') +
        (data.delegate?.address ?? '');
      const input = Buffer.from(payload);
      const hash = cryptob.createHash('sha512').update(input).digest('hex');
      if (payload && payload !== '[]') {
        let availableBalance: number = 0;
        if (data?.balance) {
          try {
            availableBalance = Number(
              Big(data.balance ?? 0)
                .minus(data.stakedBalance ?? 0)
                .minus(data.unstakedBalance ?? 0)
                .toFixed(0)
            );
          } catch (e) {
            console.error(e);
          }
        }
        return {
          counter: hash,
          unknownTokenIds,
          tokens: tokenBalances,
          balance: data.balance ?? 0,
          stakedBalance: data.stakedBalance ?? 0,
          unstakedBalance: data.unstakedBalance ?? 0,
          availableBalance,
          delegate: data.delegate?.address
        };
      }
    }
    return { counter: '', tokens: tokenBalances };
  }
  async isUsedAccount(address: string): Promise<boolean> {
    const response = await fetch(`${CONSTANTS.API_URL}/accounts/${address}`);
    if (!response.ok) {
      throw new Error(`Indexer request failed: ${response.status}`);
    }
    const accountInfo = await response.json();
    return Boolean(accountInfo && (accountInfo?.type === 'user' || accountInfo?.balance || accountInfo?.tokenBalancesCount));
  }
  async getOperations(address: string, knownTokenIds: string[], wallet: WalletObject, signal?: AbortSignal): Promise<any> {
    const previous = this.activitySyncQueues.get(address) ?? Promise.resolve();
    const generation = this.activitySyncGeneration;
    const sync = previous.catch(() => undefined).then(() => this.getOperationsSerial(address, knownTokenIds, wallet, signal, generation));
    this.activitySyncQueues.set(
      address,
      sync.then(
        () => undefined,
        () => undefined
      )
    );
    return sync;
  }

  private async getOperationsSerial(
    address: string,
    knownTokenIds: string[],
    wallet: WalletObject,
    signal: AbortSignal | undefined,
    generation: number
  ): Promise<any> {
    const state = this.activityStates.get(address);
    if (!state || state.pollsSinceFull >= this.ACTIVITY_FULL_RESYNC_POLLS) {
      return this.fullActivitySync(address, knownTokenIds, wallet, signal, generation);
    }
    return this.deltaActivitySync(address, knownTokenIds, wallet, signal, generation, state);
  }

  private activityOperationsUrl(address: string, cursor: number | null): string {
    const operationTypes = ['delegation', 'origination', 'transaction', 'staking'];
    const incremental = cursor === null ? '' : `&level.gt=${cursor}`;
    return `${CONSTANTS.API_URL}/accounts/${address}/operations?limit=${this.ACTIVITY_WINDOW_SIZE}&type=${operationTypes.join(',')}&sort=1${incremental}`;
  }

  private activityTransfersUrl(address: string, cursor: number | null): string {
    const incremental = cursor === null ? '' : `&level.gt=${cursor}`;
    return `${CONSTANTS.API_URL}/tokens/transfers?anyof.from.to=${address}&limit=${
      this.ACTIVITY_WINDOW_SIZE
    }&offset=0&sort.desc=id${incremental}&${this.selectedValues(this.TOKEN_TRANSFER_FIELDS)}`;
  }

  private activityAddress(value: any): any {
    if (value == null) {
      return value;
    }
    if (typeof value === 'string') {
      return { address: value };
    }
    return { ...value };
  }

  private cacheNativeActivityOp(op: any): CachedActivityNativeOp {
    const operationTypes = ['delegation', 'origination', 'transaction', 'staking'];
    if (!operationTypes.includes(op?.type)) {
      throw new Error('Invalid indexer operation type');
    }
    const id = this.activityInteger(op.id);
    const level = this.activityInteger(op.level);
    if (id === null || level === null) {
      throw new Error('Invalid indexer operation row');
    }
    return {
      id,
      level,
      type: op.type,
      status: op.status,
      block: op.block,
      hash: op.hash,
      counter: op.counter,
      timestamp: op.timestamp,
      sender: this.activityAddress(op.sender),
      target: this.activityAddress(op.target),
      newDelegate: this.activityAddress(op.newDelegate),
      originatedContract: this.activityAddress(op.originatedContract),
      baker: this.activityAddress(op.baker),
      action: op.action,
      amount: op.amount,
      contractBalance: op.contractBalance,
      entrypoint: this.extractEntrypoint(op),
      hasInternals: !!op.hasInternals
    };
  }

  private cacheActivityTokenTransfer(row: any): CachedActivityTokenTransfer {
    const transfer = this.readTokenTransferRow(row);
    const id = this.activityInteger(transfer?.id);
    const level = this.activityInteger(transfer?.level);
    const contract = transfer?.token?.contract?.address;
    const tokenItemId = transfer?.token?.tokenId;
    const transactionId = transfer?.transactionId == null ? null : this.activityInteger(transfer.transactionId);
    if (id === null || level === null || !contract || tokenItemId == null || (transfer?.transactionId != null && transactionId === null)) {
      throw new Error('Invalid indexer token transfer row');
    }
    return {
      id,
      level,
      contract,
      tokenItemId: String(tokenItemId),
      fromAddress: transfer.from?.address,
      toAddress: transfer.to?.address,
      transactionId,
      amount: transfer.amount,
      timestamp: transfer.timestamp
    };
  }

  private async fetchActivityRows(address: string, opCursor: number | null, transferCursor: number | null, signal?: AbortSignal) {
    const [operationsResponse, transfersResponse] = await Promise.all([
      this.fetchRecordsWithMetadata(this.activityOperationsUrl(address, opCursor), signal),
      this.fetchRecordsWithMetadata(this.activityTransfersUrl(address, transferCursor), signal)
    ]);
    return {
      operationsResponse,
      transfersResponse,
      ops: operationsResponse.records.map((op) => this.cacheNativeActivityOp(op)),
      transfers: transfersResponse.records.map((row) => this.cacheActivityTokenTransfer(row))
    };
  }

  private async fullActivitySync(
    address: string,
    knownTokenIds: string[],
    wallet: WalletObject,
    signal: AbortSignal | undefined,
    generation: number
  ): Promise<any> {
    const { operationsResponse, transfersResponse, ops, transfers } = await this.fetchActivityRows(address, null, null, signal);
    this.preserveCachedActivityMetadata(this.activityStates.get(address)?.transfers ?? [], transfers, this.activityStates.get(address)?.transferCursor ?? -1);
    const result = await this.buildActivityOperations(address, knownTokenIds, wallet, ops, transfers, signal);
    if (generation === this.activitySyncGeneration) {
      if (operationsResponse.tzktLevel !== null && transfersResponse.tzktLevel !== null) {
        this.activityStates.set(address, {
          opCursor: Math.max(0, operationsResponse.tzktLevel - this.ACTIVITY_FINALITY_DEPTH),
          transferCursor: Math.max(0, transfersResponse.tzktLevel - this.ACTIVITY_FINALITY_DEPTH),
          ops,
          transfers,
          hadFullOps: ops.length === this.ACTIVITY_WINDOW_SIZE,
          hadFullTransfers: transfers.length === this.ACTIVITY_WINDOW_SIZE,
          pollsSinceFull: 0
        });
      } else {
        this.activityStates.delete(address);
      }
    }
    return result;
  }

  private preserveCachedActivityMetadata<T extends { id: number; level: number }>(cachedRows: T[], incomingRows: T[], cursor: number): void {
    const cachedById = new Map<number, T>();
    for (const row of cachedRows) {
      cachedById.set(row.id, row);
    }
    for (const row of incomingRows) {
      const cached = cachedById.get(row.id) as any;
      const incoming = row as any;
      if (!cached || cached.level > cursor) {
        continue;
      }
      if (cached.hash && incoming.hash === undefined) {
        incoming.hash = cached.hash;
      }
      if (cached.block && incoming.block === undefined) {
        incoming.block = cached.block;
      }
    }
  }

  private mergeActivityWindow<T extends { id: number; level: number }>(
    cachedRows: T[],
    incomingRows: T[],
    cursor: number,
    hadFull: boolean
  ): { rows: T[]; shrunk: boolean } {
    this.preserveCachedActivityMetadata(cachedRows, incomingRows, cursor);
    if (incomingRows.length >= this.ACTIVITY_WINDOW_SIZE) {
      return { rows: incomingRows.slice(0, this.ACTIVITY_WINDOW_SIZE), shrunk: false };
    }
    const rowsById = new Map<number, T>();
    for (const row of cachedRows) {
      if (row.level <= cursor) {
        rowsById.set(row.id, row);
      }
    }
    for (const row of incomingRows) {
      rowsById.set(row.id, row);
    }
    const rows = [...rowsById.values()].sort((a, b) => b.id - a.id).slice(0, this.ACTIVITY_WINDOW_SIZE);
    return { rows, shrunk: hadFull && rows.length < this.ACTIVITY_WINDOW_SIZE };
  }

  private async deltaActivitySync(
    address: string,
    knownTokenIds: string[],
    wallet: WalletObject,
    signal: AbortSignal | undefined,
    generation: number,
    state: ActivitySyncState
  ): Promise<any> {
    const { operationsResponse, transfersResponse, ops, transfers } = await this.fetchActivityRows(address, state.opCursor, state.transferCursor, signal);
    const mergedOps = this.mergeActivityWindow(state.ops, ops, state.opCursor, state.hadFullOps);
    const mergedTransfers = this.mergeActivityWindow(state.transfers, transfers, state.transferCursor, state.hadFullTransfers);
    if (mergedOps.shrunk || mergedTransfers.shrunk) {
      return this.fullActivitySync(address, knownTokenIds, wallet, signal, generation);
    }

    const nextOps = mergedOps.rows;
    const nextTransfers = mergedTransfers.rows;
    const result = await this.buildActivityOperations(address, knownTokenIds, wallet, nextOps, nextTransfers, signal);
    if (operationsResponse.tzktLevel === null || transfersResponse.tzktLevel === null) {
      if (generation === this.activitySyncGeneration) {
        this.activityStates.delete(address);
      }
      return result;
    }
    if (generation === this.activitySyncGeneration) {
      this.activityStates.set(address, {
        opCursor: Math.max(state.opCursor, operationsResponse.tzktLevel - this.ACTIVITY_FINALITY_DEPTH),
        transferCursor: Math.max(state.transferCursor, transfersResponse.tzktLevel - this.ACTIVITY_FINALITY_DEPTH),
        ops: nextOps,
        transfers: nextTransfers,
        hadFullOps: nextOps.length === this.ACTIVITY_WINDOW_SIZE,
        hadFullTransfers: nextTransfers.length === this.ACTIVITY_WINDOW_SIZE,
        pollsSinceFull: state.pollsSinceFull + 1
      });
    }
    return result;
  }

  private mapNativeActivityOps(ops: CachedActivityNativeOp[], address: string, wallet: WalletObject): Activity[] {
    return ops
      .map((op) => {
        if (!op.hasInternals || !wallet.getAccount(op.target.address)) {
          const status: OpStatus = op.status === 'applied' ? OpStatus.CONFIRMED : OpStatus.FAILED;
          let destination = { address: '' };
          let amount = '0';
          let entrypoint = '';
          let opId = '';
          switch (op.type) {
            case 'transaction':
              if (address !== op.target.address && address !== op.sender.address) {
                return null;
              }
              destination = op.target;
              amount = op.amount.toString();
              entrypoint = op.entrypoint;
              opId = op?.id ? `t${op.id}` : '';
              break;
            case 'delegation':
              if (address !== op.sender.address) {
                return null;
              }
              destination = op.newDelegate ? op.newDelegate : { address: '' };
              amount = '0';
              opId = op?.id ? `d${op.id}` : '';
              break;
            case 'origination':
              destination = op.originatedContract;
              if (op.contractBalance) {
                amount = op.contractBalance.toString();
              }
              opId = op?.id ? `o${op.id}` : '';
              break;
            case 'staking':
              destination = op.baker;
              entrypoint = op.action;
              amount = op.amount.toString();
              break;
          }
          const activity: Activity = {
            type: op.type,
            block: op.block,
            status,
            amount,
            source: op.sender,
            destination,
            hash: op.hash,
            counter: op.counter,
            timestamp: new Date(op.timestamp).getTime(),
            entrypoint,
            opId
          };
          return activity;
        }
      })
      .filter((obj) => obj);
  }

  private async buildActivityOperations(
    address: string,
    knownTokenIds: string[],
    wallet: WalletObject,
    nativeRows: CachedActivityNativeOp[],
    transferRows: CachedActivityTokenTransfer[],
    signal?: AbortSignal
  ): Promise<any> {
    const unknownTokenIds = [];
    const ops = this.mapNativeActivityOps(nativeRows, address, wallet);
    const txMeta = new Map<number, { hash: string; block: string }>();
    for (const transfer of transferRows) {
      if (transfer.transactionId !== null && transfer.hash && transfer.block) {
        txMeta.set(transfer.transactionId, { hash: transfer.hash, block: transfer.block });
      }
    }
    for (const op of nativeRows) {
      if (op.type === 'transaction' && op.hash && op.block) {
        txMeta.set(op.id, { hash: op.hash, block: op.block });
      }
    }

    const missingIds = new Set<number>();
    const includedTransfers: CachedActivityTokenTransfer[] = [];
    for (const transfer of transferRows) {
      if (this.subjectService.blocklist.value.includes(transfer.contract)) {
        continue;
      }
      const tokenId = `${transfer.contract}:${transfer.tokenItemId}`;
      if (!knownTokenIds.includes(tokenId)) {
        unknownTokenIds.push(tokenId);
      }
      includedTransfers.push(transfer);
      if (transfer.transactionId !== null && !txMeta.has(transfer.transactionId)) {
        missingIds.add(transfer.transactionId);
      }
    }

    if (missingIds.size) {
      const extra = await this.getHashAndBlockByIds([...missingIds], signal);
      for (const transfer of transferRows) {
        if (transfer.transactionId === null) {
          continue;
        }
        const metadata = extra[`t${transfer.transactionId}`];
        if (metadata) {
          transfer.hash = metadata.hash;
          transfer.block = metadata.block;
          txMeta.set(transfer.transactionId, metadata);
        }
      }
    }

    for (const transfer of transferRows) {
      const metadata = transfer.transactionId === null ? undefined : txMeta.get(transfer.transactionId);
      if (metadata) {
        transfer.hash = metadata.hash;
        transfer.block = metadata.block;
      }
    }

    const tokenArr = includedTransfers.map((transfer) => {
      const tokenId = `${transfer.contract}:${transfer.tokenItemId}`;
      const metadata = transfer.transactionId === null ? undefined : txMeta.get(transfer.transactionId);
      const source: any = { address: transfer.fromAddress };
      const activity: Activity = {
        type: 'transaction',
        block: metadata?.block ?? '',
        hash: metadata?.hash ?? '',
        status: OpStatus.CONFIRMED,
        amount: transfer.amount,
        tokenId,
        source,
        destination: { address: transfer.toAddress ?? '' },
        timestamp: new Date(transfer.timestamp).getTime(),
        opId: transfer.transactionId ? `t${transfer.transactionId}` : undefined
      };
      return activity;
    });

    let operations = tokenArr
      .concat(ops)
      .filter((op) => op?.entrypoint !== 'transfer' && op?.entrypoint !== 'claim')
      .sort(function (a: any, b: any) {
        if (b.timestamp === a.timestamp && a.opId && b.opId) {
          return parseInt(new Big(b.opId.substring(1)).minus(a.opId.substring(1)).toString());
        }
        return b.timestamp - a.timestamp;
      });
    return { operations, unknownTokenIds };
  }
  private extractEntrypoint(op: any): string {
    return op?.entrypoint ?? op?.parameter?.entrypoint ?? '';
  }
  async getTokenMetadata(contractAddress: string, id: string, metadataSource: MetadataSource): Promise<TokenMetadata> {
    let meta;
    let tokenType = 'FA2';
    const tokenId = `${contractAddress}:${id}`;
    if (this.tokenBalanceCache[tokenId]) {
      meta = this.tokenBalanceCache[tokenId].token.metadata;
      tokenType = this.tokenBalanceCache[tokenId].token.standard && this.tokenBalanceCache[tokenId].token.standard === 'fa1.2' ? 'FA1.2' : 'FA2';
    }
    if (meta) {
      meta = this.prepareMetadata(meta, contractAddress, id);
    }
    if (!meta || metadataSource === MetadataSource.TaquitoOnly) {
      meta = null;
    }
    if (!meta && metadataSource !== MetadataSource.TaquitoOnly) {
      const tzktToken = (await this.takePortfolioToken(tokenId)) ?? (await this.getTokenMetadataWithTzkt(contractAddress, id));
      if (tzktToken) {
        tokenType = tzktToken.standard === 'fa1.2' ? 'FA1.2' : 'FA2';
      }
      if (tzktToken?.metadata) {
        meta = this.prepareMetadata(tzktToken.metadata, contractAddress, id);
      }
    }
    if (!meta && metadataSource !== MetadataSource.TzktOnly && CONSTANTS.MAINNET) {
      console.debug('fallback on taquito', { contractAddress, id });
      meta = await this.getTokenMetadataWithTaquito(contractAddress, id);
      if (meta) {
        meta = this.prepareMetadata(meta, contractAddress, id);
      }
    }
    if (!meta) {
      console.warn(`cannot find token_id ${id} for contract: ${contractAddress}`);
      return null;
    }
    return { ...meta, tokenType };
  }

  private prepareMetadata(meta: any, contractAddress: string, id: string): any {
    this.normalizeMetadata(meta, contractAddress, id);
    this.filterMetadata(meta);
    if (meta?.decimals === undefined) {
      meta.decimals = 0;
    }
    if (!(meta && (meta.name || meta.symbol) && !isNaN(meta.decimals) && meta.decimals >= 0)) {
      return null;
    }
    return meta;
  }

  /** Starts one read for many new tokens. `getTokenMetadata` waits for it and uses each entry once. */
  loadPortfolioMetadata(address: string, tokenIds: string[]): void {
    const read = this.readPortfolioMetadata(address).catch((e) => {
      console.warn('Portfolio metadata read failed', e);
      return new Map<string, any>();
    });
    for (const tokenId of tokenIds) {
      this.portfolioReads.set(tokenId, read);
    }
  }

  private async readPortfolioMetadata(address: string): Promise<Map<string, any>> {
    const tokens = new Map<string, any>();
    for (let offset = 0; ; offset += this.TZKT_TOKEN_QUERY_SIZE) {
      const rows = await this.fetchRecordsWithTimeout(
        `${CONSTANTS.API_URL}/tokens/balances?account=${address}&offset=${offset}&limit=${this.TZKT_TOKEN_QUERY_SIZE}&balance.ne=0&${this.selectedValues(
          this.PORTFOLIO_METADATA_FIELDS
        )}`,
        this.PORTFOLIO_METADATA_TIMEOUT_MS
      );
      for (const row of rows) {
        const token = this.readTokenMetadataRow(row);
        if (!token?.contract?.address || token?.tokenId === null || token?.tokenId === undefined) {
          continue;
        }
        tokens.set(`${token.contract.address}:${token.tokenId}`, { standard: token.standard, metadata: token.metadata });
      }
      if (rows.length < this.TZKT_TOKEN_QUERY_SIZE) {
        return tokens;
      }
    }
  }

  private async takePortfolioToken(tokenId: string): Promise<any> {
    const read = this.portfolioReads.get(tokenId);
    if (!read) {
      return null;
    }
    this.portfolioReads.delete(tokenId);
    return (await read).get(tokenId) ?? null;
  }

  private async fetchRecordsWithTimeout(url: string, timeoutMs: number): Promise<any[]> {
    // AbortSignal.timeout is missing in iOS Safari 15, which the browserslist query still includes.
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      return await this.fetchRecords(url, controller.signal);
    } finally {
      clearTimeout(timer);
    }
  }

  private async getTokenMetadataWithTzkt(contractAddress: string, id: string): Promise<any> {
    try {
      const fields = 'contract.address,tokenId,standard,metadata';
      const rows = await this.fetchRecordsWithTimeout(
        `${CONSTANTS.API_URL}/tokens?contract=${contractAddress}&tokenId=${id}&limit=1&${this.selectedValues(fields)}`,
        this.TOKEN_METADATA_TIMEOUT_MS
      );
      const row = rows[0];
      if (!Array.isArray(row)) {
        return row;
      }
      return {
        contract: { address: row[0] },
        tokenId: row[1],
        standard: row[2],
        metadata: row[3]
      };
    } catch (e) {
      return null;
    }
  }

  async getTokenMetadataWithTaquito(contractAddress, id) {
    try {
      const contract = await this.Tezos.contract.at(contractAddress, tzip12);
      let metadata: any;
      if (['KT1TnVQhjxeNvLutGvzwZvYtC7vKRpwPWhc6'].includes(contractAddress)) {
        // nl hotfix
        const contract = await this.Tezos.contract.at(contractAddress);
        const storage: any = await contract.storage();
        const parsed_uri = storage.token_metadata_uri.replace('{tokenId}', id);
        const response = await (await fetch(parsed_uri)).json();
        if (response) {
          response.tokenId = id;
          metadata = response;
        }
      } else {
        metadata = await contract.tzip12().getTokenMetadata(new BigNumber(id));
      }
      return metadata;
    } catch (e) {
      return null;
    }
  }
  async getAllTokenBalances(address: string, signal?: AbortSignal, account?: TokenBalanceAccountContext): Promise<Array<Token>> {
    const previous = this.tokenBalanceSyncQueues.get(address) ?? Promise.resolve();
    const generation = this.tokenBalanceSyncGeneration;
    const sync = previous.catch(() => undefined).then(() => this.syncTokenBalances(address, signal, account, generation));
    this.tokenBalanceSyncQueues.set(
      address,
      sync.then(
        () => undefined,
        () => undefined
      )
    );
    return sync;
  }

  private async syncTokenBalances(
    address: string,
    signal: AbortSignal | undefined,
    account: TokenBalanceAccountContext | undefined,
    generation: number
  ): Promise<Array<Token>> {
    const tokenBalancesCount = typeof account?.tokenBalancesCount === 'number' ? account.tokenBalancesCount : null;
    if (account && typeof account.tokenTransfersCount !== 'number') {
      account.tokenTransfersCount = 0;
    }
    if (tokenBalancesCount === 0) {
      if (generation === this.tokenBalanceSyncGeneration) {
        this.tokenBalanceStates.delete(address);
      }
      return [];
    }
    const state = this.tokenBalanceStates.get(address);
    const hasIndexerHead = typeof account?.tzktLevel === 'number';
    const canUseDelta = !!state && tokenBalancesCount !== null && state.tokenBalancesCount === tokenBalancesCount && hasIndexerHead;
    if (!canUseDelta || state.pollsSinceFull >= this.TOKEN_FULL_RESYNC_POLLS) {
      return this.fullTokenBalanceSync(address, signal, account, generation, tokenBalancesCount !== null && hasIndexerHead);
    }
    return this.deltaTokenBalanceSync(address, signal, account, generation, state);
  }

  private tokenBalanceKey(contract: string, tokenId: any, entrypoint: string | null): string {
    return JSON.stringify([contract, String(tokenId), entrypoint ?? null]);
  }

  private validSyncRow(row: any): boolean {
    return row?.balance != null && row.token?.contract?.address && row.token?.tokenId != null;
  }

  private toSyncRow(row: any): TokenBalanceSyncRow | null {
    if (!this.validSyncRow(row)) {
      return null;
    }
    const contract = row.token.contract.address;
    const tokenItemId = String(row.token.tokenId);
    const entrypoint = row.entrypoint ?? null;
    return {
      key: this.tokenBalanceKey(contract, tokenItemId, entrypoint),
      tokenId: `${contract}:${tokenItemId}`,
      contract,
      tokenItemId,
      balance: String(row.balance),
      entrypoint,
      standard: row.token.standard
    };
  }

  private sortedTokenBalances(rows: Iterable<TokenBalanceSyncRow>): Array<Token> {
    return [...rows]
      .sort((a, b) => {
        if (a.key < b.key) {
          return -1;
        }
        if (a.key > b.key) {
          return 1;
        }
        return 0;
      })
      .map((row) => ({ tokenId: row.tokenId, balance: row.balance }));
  }

  private cacheTokenBalanceRows(rows: Iterable<TokenBalanceSyncRow>) {
    for (const row of rows) {
      this.tokenBalanceCache[row.tokenId] = {
        balance: row.balance,
        token: {
          contract: { address: row.contract },
          tokenId: row.tokenItemId,
          standard: row.standard
        },
        entrypoint: row.entrypoint
      };
    }
  }

  private async fetchTokenBalanceChanges(
    address: string,
    lowerLevelExclusive: number,
    upperLevelInclusive: number | null,
    signal?: AbortSignal
  ): Promise<{ records: any[]; responseLevel: number | null; complete: boolean }> {
    const changedRows: any[] = [];
    let lastId: number | null = null;
    let responseLevel: number | null = null;
    let complete = true;
    while (true) {
      const keyset = lastId === null ? '' : `&id.gt=${lastId}`;
      const upperBound = upperLevelInclusive === null ? '' : `&lastLevel.le=${upperLevelInclusive}`;
      const response = await this.fetchRecordsWithMetadata(
        `${CONSTANTS.API_URL}/tokens/balances?account=${address}&lastLevel.gt=${lowerLevelExclusive}${upperBound}&sort.asc=id&limit=${
          this.TZKT_TOKEN_QUERY_SIZE
        }${keyset}&${this.selectedValues(this.TOKEN_BALANCE_DELTA_FIELDS)}`,
        signal
      );
      if (response.tzktLevel !== null) {
        responseLevel = responseLevel === null ? response.tzktLevel : Math.min(responseLevel, response.tzktLevel);
      }
      const records = response.records.map((row) => this.readTokenBalanceRow(row));
      changedRows.push(...records);
      if (records.length < this.TZKT_TOKEN_QUERY_SIZE) {
        break;
      }
      const lastRowId = Number(records[records.length - 1]?.id);
      if (!Number.isSafeInteger(lastRowId) || lastRowId <= (lastId ?? 0)) {
        complete = false;
        break;
      }
      lastId = lastRowId;
    }
    return { records: changedRows, responseLevel, complete };
  }

  private async fullTokenBalanceSync(
    address: string,
    signal: AbortSignal | undefined,
    account: TokenBalanceAccountContext | undefined,
    generation: number,
    cacheable: boolean
  ): Promise<Array<Token>> {
    const rows = new Map<string, TokenBalanceSyncRow>();
    const useKeyset = (account?.tokenBalancesCount ?? 0) >= this.TZKT_TOKEN_QUERY_SIZE;
    let cacheComplete = cacheable && typeof account?.tzktLevel === 'number';
    let scanStartLevel: number | null = null;
    let scanEndLevel: number | null = null;
    let offset = 0;
    let lastId: number | null = null;
    while (true) {
      const pagination = useKeyset ? `&sort.asc=id${lastId === null ? '' : `&id.gt=${lastId}`}` : `&offset=${offset}`;
      const response = await this.fetchRecordsWithMetadata(
        `${CONSTANTS.API_URL}/tokens/balances?account=${address}${pagination}&limit=${this.TZKT_TOKEN_QUERY_SIZE}&balance.ne=0&${this.selectedValues(
          useKeyset ? this.TOKEN_BALANCE_KEYSET_FIELDS : this.TOKEN_BALANCE_FIELDS
        )}`,
        signal
      );
      if (response.tzktLevel !== null) {
        if (scanStartLevel === null) {
          scanStartLevel = response.tzktLevel;
        }
        scanEndLevel = response.tzktLevel;
      } else {
        cacheComplete = false;
      }
      const records = response.records.map((row) => this.readTokenBalanceRow(row));
      for (const row of records) {
        const syncRow = this.toSyncRow(row);
        if (syncRow) {
          rows.set(syncRow.key, syncRow);
        }
      }
      if (records.length < this.TZKT_TOKEN_QUERY_SIZE) {
        break;
      }
      if (useKeyset) {
        const lastRowId = Number(records[records.length - 1]?.id);
        if (!Number.isSafeInteger(lastRowId) || lastRowId <= (lastId ?? 0)) {
          throw new Error('Invalid token balance page');
        }
        lastId = lastRowId;
      } else {
        cacheComplete = false;
        offset += this.TZKT_TOKEN_QUERY_SIZE;
      }
    }

    const provisionalRows = new Map<string, number>();
    const cursor = scanStartLevel === null ? 0 : Math.max(0, scanStartLevel - this.TOKEN_SYNC_FINALITY_DEPTH);
    if (scanStartLevel !== null && scanEndLevel !== null) {
      const tailRows = await this.fetchTokenBalanceChanges(address, cursor, scanEndLevel, signal);
      cacheComplete = cacheComplete && tailRows.complete;
      for (const row of tailRows.records) {
        const rowLevel = Number(row.lastLevel);
        const syncRow = this.toSyncRow(row);
        if (!Number.isFinite(rowLevel) || !syncRow) {
          continue;
        }
        if (syncRow.balance === '0') {
          rows.delete(syncRow.key);
          provisionalRows.delete(syncRow.key);
        } else {
          rows.set(syncRow.key, syncRow);
          provisionalRows.set(syncRow.key, rowLevel);
        }
      }
    } else {
      cacheComplete = false;
    }

    this.cacheTokenBalanceRows(rows.values());
    const activeCountMatches = typeof account?.activeTokensCount !== 'number' || rows.size === account.activeTokensCount;
    if (generation === this.tokenBalanceSyncGeneration && cacheComplete && account?.tokenBalancesCount != null && activeCountMatches) {
      this.tokenBalanceStates.set(address, {
        cursor,
        rows,
        pollsSinceFull: 0,
        tokenBalancesCount: account.tokenBalancesCount,
        tokenTransfersCount: account.tokenTransfersCount ?? 0,
        pendingTokenTransfersCount: account.tokenTransfersCount ?? 0,
        pendingTokenTransfersLevel: scanEndLevel,
        provisionalRows
      });
    }
    return this.sortedTokenBalances(rows.values());
  }

  private async deltaTokenBalanceSync(
    address: string,
    signal: AbortSignal | undefined,
    account: TokenBalanceAccountContext,
    generation: number,
    state: TokenBalanceSyncState
  ): Promise<Array<Token>> {
    const accountTransfersCount = account.tokenTransfersCount ?? 0;
    const hasPendingCount = state.pendingTokenTransfersCount !== null;
    const countChanged = accountTransfersCount !== state.tokenTransfersCount;
    if (!hasPendingCount && state.provisionalRows.size === 0 && !countChanged) {
      if (typeof account.activeTokensCount === 'number' && state.rows.size !== account.activeTokensCount) {
        return this.fullTokenBalanceSync(address, signal, account, generation, true);
      }
      if (generation === this.tokenBalanceSyncGeneration) {
        this.tokenBalanceStates.set(address, {
          ...state,
          cursor: Math.max(state.cursor, account.tzktLevel - this.TOKEN_SYNC_FINALITY_DEPTH),
          pollsSinceFull: state.pollsSinceFull + 1
        });
      }
      return this.sortedTokenBalances(state.rows.values());
    }

    let pendingCount = state.pendingTokenTransfersCount;
    let pendingLevel = state.pendingTokenTransfersLevel;
    const newCountObserved = countChanged && accountTransfersCount !== pendingCount;
    if (!hasPendingCount || newCountObserved) {
      pendingCount = accountTransfersCount;
      pendingLevel = account.tzktLevel;
    }

    const headWatermark = account.tzktLevel - this.TOKEN_SYNC_FINALITY_DEPTH;
    // Do not cap this scan at the account-response level: a row rewritten in a
    // block arriving before the balance response must still be observed, or it
    // would look identical to a row deleted by a reorg.
    const deltaRows = await this.fetchTokenBalanceChanges(address, state.cursor, null, signal);
    if (!deltaRows.complete || deltaRows.responseLevel === null) {
      return this.fullTokenBalanceSync(address, signal, account, generation, true);
    }

    // Apply rows through the indexer head so balances stay fresh, but only the
    // finalized watermark may advance the persistent cursor. Rows above that
    // watermark stay provisional and are re-read until they finalize or disappear.
    const responseWatermark = deltaRows.responseLevel === null ? headWatermark : deltaRows.responseLevel - this.TOKEN_SYNC_FINALITY_DEPTH;
    const watermark = Math.min(headWatermark, responseWatermark);
    const nextRows = new Map(state.rows);
    const nextProvisionalRows = new Map(state.provisionalRows);
    const confirmedKeys = new Set<string>();
    let appliedRowCount = 0;
    for (const row of deltaRows.records) {
      const rowLevel = Number(row.lastLevel);
      const syncRow = this.toSyncRow(row);
      if (!Number.isFinite(rowLevel) || !syncRow) {
        continue;
      }
      appliedRowCount++;
      if (syncRow.balance === '0') {
        nextRows.delete(syncRow.key);
      } else {
        nextRows.set(syncRow.key, syncRow);
      }
      if (rowLevel > watermark) {
        nextProvisionalRows.set(syncRow.key, rowLevel);
      } else {
        nextProvisionalRows.delete(syncRow.key);
        confirmedKeys.add(syncRow.key);
      }
    }

    // A provisional row missing once its level is inside the finalized scan
    // window was created by a reverted block. Rows that predated the reverted
    // block are rewritten by TzKT at the reverted level and are seen above.
    for (const [key, level] of nextProvisionalRows) {
      if (level <= watermark && !confirmedKeys.has(key)) {
        nextRows.delete(key);
        nextProvisionalRows.delete(key);
      }
    }

    const pendingResolved = pendingLevel !== null && watermark >= pendingLevel;
    if (pendingResolved && accountTransfersCount !== state.tokenTransfersCount && appliedRowCount === 0) {
      return this.fullTokenBalanceSync(address, signal, account, generation, true);
    }
    if (pendingResolved && typeof account.activeTokensCount === 'number' && nextRows.size !== account.activeTokensCount) {
      return this.fullTokenBalanceSync(address, signal, account, generation, true);
    }

    this.cacheTokenBalanceRows(nextRows.values());
    if (generation === this.tokenBalanceSyncGeneration) {
      this.tokenBalanceStates.set(address, {
        cursor: Math.max(state.cursor, watermark),
        rows: nextRows,
        pollsSinceFull: state.pollsSinceFull + 1,
        tokenBalancesCount: account.tokenBalancesCount,
        tokenTransfersCount: pendingResolved ? accountTransfersCount : state.tokenTransfersCount,
        pendingTokenTransfersCount: pendingResolved ? null : pendingCount,
        pendingTokenTransfersLevel: pendingResolved ? null : pendingLevel,
        provisionalRows: nextProvisionalRows
      });
    }
    return this.sortedTokenBalances(nextRows.values());
  }
  private filterMetadata(meta: any) {
    const keys = [
      { key: 'name', type: 'string' },
      { key: 'balance', type: 'string' },
      { key: 'symbol', type: 'string' },
      { key: 'contractAddress', type: 'string' },
      { key: 'id', type: 'string' },
      { key: 'decimals', type: 'string' },
      { key: 'description', type: 'string' },
      { key: 'artifactUri', type: 'string', toAsset: true },
      { key: 'displayUri', type: 'string', toAsset: true },
      { key: 'thumbnailUri', type: 'string', toAsset: true },
      { key: 'isTransferable', type: 'boolean' },
      { key: 'shouldPreferSymbol', type: 'boolean' },
      { key: 'isBooleanAmount', type: 'boolean' },
      { key: 'series', type: 'string' },
      { key: 'ttl', type: 'string' },
      { key: 'mintingTool', type: 'string' }
    ];
    let metadata: any = {};
    for (const a of keys) {
      if (typeof meta[a.key] === a.type) {
        if (a.toAsset) {
          // extract mime type
          if (meta?.formats?.length && Array.isArray(meta?.formats)) {
            const index = meta.formats.findIndex((b) => b.uri === meta[a.key]);
            if (index !== -1 && meta.formats[index].uri && meta.formats[index].mimeType) {
              meta[a.key] = { uri: meta[a.key], mimeType: meta.formats[index].mimeType };
            }
          }
          if (typeof meta[a.key] === 'string') {
            meta[a.key] = { uri: meta[a.key], mimeType: 'unknown' };
          }
        }
        metadata[a.key] = meta[a.key];
      }
    }
    return metadata;
  }
  private normalizeMetadata(meta: any, contractAddress: string, id: string) {
    mutableConvertObjectPropertiesSnakeToCamel(meta);
    for (let key of Object.keys(meta)) {
      if (typeof meta[key] === 'number') {
        meta[key] = `${meta[key]}`;
      }
    }
    this.handleMetadataExceptions(meta, contractAddress, id);
    if (meta?.isTransferable && typeof meta?.isTransferable === 'string') {
      meta.isTransferable = meta.isTransferable?.toLowerCase() === 'false' ? false : meta.isTransferable?.toLowerCase() === 'true' ? true : undefined;
    }
    if (meta?.shouldPreferSymbol && typeof meta?.shouldPreferSymbol === 'string') {
      meta.shouldPreferSymbol =
        meta.shouldPreferSymbol?.toLowerCase() === 'false' ? false : meta.shouldPreferSymbol?.toLowerCase() === 'true' ? true : undefined;
    }
    if (meta?.isBooleanAmount && typeof meta?.isBooleanAmount === 'string') {
      meta.isBooleanAmount = meta.isBooleanAmount?.toLowerCase() === 'false' ? false : meta.isBooleanAmount?.toLowerCase() === 'true' ? true : undefined;
    }
  }
  handleMetadataExceptions(meta: any, contractAddress: string, id: string) {
    // hen
    if (meta?.symbol === 'OBJKT') {
      if (!meta.displayUri && meta.formats?.length) {
        meta.displayUri = meta.formats[0].uri;
      }
      if (meta.displayUri && meta.thumbnailUri) {
        delete meta.thumbnailUri;
      }
    }
    if (['KT1NVvPsNDChrLRH5K2cy6Sc9r1uuUwdiZQd', 'KT1CAbPGHUWvkSA9bxMPkqSgabgsjtmRYEda'].includes(contractAddress) /* Dogami */ && meta?.formats) {
      if (typeof meta.formats[0] === 'string') {
        meta.formats = JSON.parse(meta.formats);
      }
    }
    // fxHash
    if (contractAddress === 'KT1U6EHmNxJTkvaWJ4ThczG4FSDaHC21ssvi' && meta?.artifactUri) {
      delete meta.artifactUri;
    }
    // Plenty + HEH
    if (!meta.displayUri && !meta.thumbnailUri && meta?.icon) {
      meta.thumbnailUri = { uri: meta.icon, mimeType: 'unknown' };
    }
    if (
      (contractAddress === 'KT1AWoUQAuUudqpc75cGukWufbfim3GRn8h6' /* Flex */ ||
        contractAddress === 'KT1Lz7Jd6Sh1zUE66nDGS7hGnjwcyTBCiYbF' /* BV */ ||
        contractAddress === 'KT1D1XtWFoQDPtuYzbkeRJhcDgH6CDem2FkZ' /* BV */ ||
        contractAddress === 'KT1NVvPsNDChrLRH5K2cy6Sc9r1uuUwdiZQd') /* Dogami */ &&
      meta?.formats?.length
    ) {
      meta.displayUri = meta.artifactUri = meta.formats?.find((f) => f?.mimeType?.startsWith('model/')) ?? meta.displayUri;
    }
    if (contractAddress === 'KT1NVvPsNDChrLRH5K2cy6Sc9r1uuUwdiZQd') {
      // override wrong mimeType
      meta.thumbnailUri = { uri: meta.thumbnailUri, mimeType: 'video/mp4' };
    }
    // Rarible
    if (contractAddress === 'KT18pVpRXKPY2c4U2yFEGSH3ZnhB2kL8kwXS') {
      meta.thumbnailUri = meta.displayUri = meta.formats[0].uri;
    }
  }
  async getEntrypointMicheline(contract: string, entrypoint: string) {
    return (await (await fetch(`${CONSTANTS.API_URL}/contracts/${contract}/entrypoints/${entrypoint}?micheline=true&json=false`)).json())?.michelineParameters;
  }
}
export function mutableConvertObjectPropertiesSnakeToCamel(data: Object) {
  for (const key in data) {
    if (key.charAt(0).toLowerCase() !== key.charAt(0)) {
      data[key.charAt(0).toLowerCase() + key.slice(1)] = data[key];
    }
    if (key.indexOf('_') !== -1) {
      const aryCamelKey = [];
      for (let i = 0; i < key.length; i++) {
        const char = key.charAt(i);
        if (char === '_') {
          aryCamelKey.push(key.charAt(i + 1).toUpperCase());
          i++;
        } else {
          aryCamelKey.push(char);
        }
      }
      const camelKey = aryCamelKey.join('');
      if (!data.hasOwnProperty(camelKey)) {
        data[camelKey] = data[key];
        delete data[key];
      }
    }
  }
}
