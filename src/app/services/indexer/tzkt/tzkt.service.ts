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
  private readonly TOKEN_BALANCE_FIELDS = 'balance,token.contract.address,token.tokenId,token.standard';
  private readonly PORTFOLIO_METADATA_FIELDS = 'token.contract.address,token.tokenId,token.standard,token.metadata';
  private readonly TOKEN_METADATA_TIMEOUT_MS = 10000;
  private readonly PORTFOLIO_METADATA_TIMEOUT_MS = 30000;
  private readonly portfolioReads = new Map<string, Promise<Map<string, any>>>();
  private readonly TOKEN_TRANSFER_FIELDS = 'token.contract.address,token.tokenId,from.address,to.address,transactionId,amount,timestamp';
  Tezos: TezosToolkit;

  constructor(private subjectService: SubjectService) {
    this.Tezos = new TezosToolkit(CONSTANTS.NODE_URL[0]);
    const customHandlers = new Map<string, Handler>([
      ['ipfs', new IpfsHttpHandler(IPFS_GATEWAY)],
      ['tezos-storage', new TezosStorageHandler()]
    ]);
    const customMetadataProvider = new MetadataProvider(customHandlers);
    this.Tezos.addExtension(new Tzip12Module(customMetadataProvider));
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

  private selectedValues(fields: string): string {
    return `select.values=${encodeURIComponent(fields)}`;
  }

  private readTokenBalanceRow(row: any): any {
    if (!Array.isArray(row)) {
      return row;
    }
    return {
      balance: row[0],
      token: {
        contract: { address: row[1] },
        tokenId: row[2],
        standard: row[3]
      }
    };
  }

  private readTokenTransferRow(row: any): any {
    if (!Array.isArray(row)) {
      return row;
    }
    return {
      token: {
        contract: { address: row[0] },
        tokenId: row[1]
      },
      from: row[2] == null ? undefined : { address: row[2] },
      to: row[3] == null ? undefined : { address: row[3] },
      transactionId: row[4],
      amount: row[5],
      timestamp: row[6]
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
    const response = await fetch(`${CONSTANTS.API_URL}/accounts/${address}`, { signal });
    if (response.status === 204) {
      return { counter: '', tokens: [] };
    }
    if (!response.ok) {
      throw new Error(`Indexer account request failed (${response.status})`);
    }
    const data = await response.json();
    if (data?.address !== address) {
      throw new Error('Invalid indexer account response');
    }
    const tokenBalances = address.startsWith('tz') ? await this.getAllTokenBalances(address, signal) : [];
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
        } else {
          return 1;
        }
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
    const accountInfo = await (await fetch(`${CONSTANTS.API_URL}/accounts/${address}`)).json();
    return Boolean(accountInfo && (accountInfo?.type === 'user' || accountInfo?.balance || accountInfo?.tokenBalancesCount));
  }
  async getOperations(address: string, knownTokenIds: string[], wallet: WalletObject, signal?: AbortSignal): Promise<any> {
    const operationTypes = ['delegation', 'origination', 'transaction', 'staking'];
    const ops = await fetch(`${CONSTANTS.API_URL}/accounts/${address}/operations?limit=20&type=${operationTypes.join(',')}`, { signal })
      .then((response) => this.readRecords(response))
      .then((data) =>
        data
          .map((op) => {
            if (!operationTypes.includes(op?.type)) {
              throw new Error('Invalid indexer operation type');
            }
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
                  entrypoint = this.extractEntrypoint(op);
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
          .filter((obj) => obj)
      );
    const unknownTokenIds: string[] = [];
    const tokenTxs = (
      await this.fetchRecords(
        `${CONSTANTS.API_URL}/tokens/transfers?anyof.from.to=${address}&limit=20&offset=0&sort.desc=id&${this.selectedValues(this.TOKEN_TRANSFER_FIELDS)}`,
        signal
      )
    ).map((row) => this.readTokenTransferRow(row));
    const tokenArr = [];
    const opIds = [];
    for (let i = 0; i < tokenTxs.length; ++i) {
      if (this.subjectService.blocklist.value.includes(tokenTxs[i].token.contract.address)) {
        continue;
      }
      const tokenId = `${tokenTxs[i].token.contract.address}:${tokenTxs[i].token.tokenId}`;
      if (tokenTxs[i].token.contract && tokenId) {
        if (!knownTokenIds.includes(tokenId)) {
          unknownTokenIds.push(tokenId);
        }
        const source: any = { address: tokenTxs[i].from?.address };
        if (tokenTxs[i].from === '' && tokenTxs[i].token.contract) {
          source.address = tokenTxs[i].contract.address;
        }
        if (tokenTxs[i].transactionId) {
          opIds.push(tokenTxs[i].transactionId);
        }
        const activity: Activity = {
          type: 'transaction',
          block: '',
          hash: '',
          status: OpStatus.CONFIRMED,
          amount: tokenTxs[i].amount,
          tokenId,
          source,
          destination: { address: tokenTxs[i].to?.address ?? '' },
          timestamp: new Date(tokenTxs[i].timestamp).getTime(),
          opId: tokenTxs[i].transactionId ? `t${tokenTxs[i].transactionId}` : undefined
        };
        tokenArr.push(activity);
      }
    }
    const extra = await this.getHashAndBlockByIds(opIds, signal);
    for (const token of tokenArr) {
      if (extra[token?.opId]) {
        token.block = extra[token?.opId].block;
        token.hash = extra[token?.opId].hash;
      }
    }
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
      for (const [contract, id, standard, metadata] of rows) {
        tokens.set(`${contract}:${id}`, { standard, metadata });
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
  async getAllTokenBalances(address: string, signal?: AbortSignal): Promise<Array<Token>> {
    const fetchToken = async (offset: number): Promise<Array<any>> => {
      const records = (
        await this.fetchRecords(
          `${CONSTANTS.API_URL}/tokens/balances?account=${address}&offset=${offset}&limit=${this.TZKT_TOKEN_QUERY_SIZE}&balance.ne=0&${this.selectedValues(
            this.TOKEN_BALANCE_FIELDS
          )}`,
          signal
        )
      ).map((row) => this.readTokenBalanceRow(row));
      if (records.length === this.TZKT_TOKEN_QUERY_SIZE) {
        return [...records, ...(await fetchToken(offset + this.TZKT_TOKEN_QUERY_SIZE))];
      }
      return records;
    };
    let tzktTokensResponse = await fetchToken(0);
    const tokenBalances: Token[] = [];
    for (let i = 0; i < tzktTokensResponse.length; ++i) {
      if (tzktTokensResponse[i]?.balance && tzktTokensResponse[i].token?.contract?.address && tzktTokensResponse[i].token?.tokenId != null) {
        const tokenId: string = `${tzktTokensResponse[i].token.contract.address}:${tzktTokensResponse[i].token.tokenId}`;
        tokenBalances.push({ tokenId, balance: tzktTokensResponse[i].balance });
        this.tokenBalanceCache[tokenId] = tzktTokensResponse[i];
      }
    }
    return tokenBalances;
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
