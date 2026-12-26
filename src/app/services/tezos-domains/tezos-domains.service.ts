// https://gitlab.com/tezos-domains/client
import { TezosToolkit } from '@taquito/taquito';
import { TaquitoTezosDomainsClient } from '@tezos-domains/taquito-client';
import { Tzip16Module, DEFAULT_HANDLERS, MetadataProvider, IpfsHttpHandler } from '@taquito/tzip16';
import { Injectable } from '@angular/core';
import { CONSTANTS } from '../../../environments/environment';
import { SupportedNetworkType } from '@tezos-domains/core';
import { IPFS_GATEWAY } from '../../libraries/ipfs';

@Injectable({
  providedIn: 'root'
})
export class TezosDomainsService {
  private client: TaquitoTezosDomainsClient;
  unsupportedNetwork = false;
  private queue = [];
  pending = false;
  private readonly REVERSE_RECORDS_TIMEOUT_MS = 30000;
  constructor() {
    const tezosToolkit = new TezosToolkit(CONSTANTS.NODE_URL[0]);
    const handlers = new Map(DEFAULT_HANDLERS);
    handlers.set('ipfs', new IpfsHttpHandler(IPFS_GATEWAY));
    tezosToolkit.addExtension(new Tzip16Module(new MetadataProvider(handlers)));
    const options = { caching: { enabled: false } };
    try {
      this.client = new TaquitoTezosDomainsClient({
        tezos: tezosToolkit,
        network: <SupportedNetworkType>CONSTANTS.NETWORK,
        ...options
      });
    } catch (e) {
      if (e?.message && e.message.includes('Supported built-in networks are:') && !CONSTANTS.MAINNET) {
        console.warn(`Tezos Domains disabled: no built-in configuration for network ${CONSTANTS.NETWORK}`);
        this.unsupportedNetwork = true;
      } else {
        throw e;
      }
    }
  }
  async getAddressFromDomain(domain: string) {
    if (this.unsupportedNetwork) {
      return { pkh: '' };
    }
    const address = await this.client.resolver.resolveNameToAddress(domain);
    if (!address) {
      return { pkh: '' };
    }
    return { pkh: address };
  }
  async getDomainFromAddress(address: string): Promise<string> {
    if (!this.pending) {
      this.pending = true;
      this.collect();
    }
    return new Promise((resolve, reject) => {
      this.queue.push({ address, resolve, reject });
    });
  }
  async collect() {
    setTimeout(async () => {
      this.pending = false;
      const queue = this.queue;
      this.queue = [];
      const addresses = [...new Set(queue.map((q) => q.address))];
      let items: Record<string, string>;
      try {
        items = await this.getDomainFromAddresses(addresses);
      } catch (e) {
        for (const q of queue) {
          q.reject(e);
        }
        return;
      }
      while (queue.length) {
        const promise = queue.shift();
        if (items[promise.address]) {
          promise.resolve(items[promise.address]);
        } else {
          promise.resolve('');
        }
      }
    }, 100);
  }
  async getDomainFromAddresses(addresses: string[]): Promise<Record<string, string>> {
    if (this.unsupportedNetwork) {
      return {};
    }
    const chunks: string[][] = [];
    for (let i = 0; i < addresses.length; i += 50) {
      chunks.push(addresses.slice(i, i + 50));
    }
    const responses = await Promise.all(chunks.map((chunk) => this.fetchReverseRecords(chunk)));
    const r: Record<string, string> = {};
    for (const response of responses) {
      for (const item of response.data.reverseRecords.items) {
        if (item?.address && item?.domain?.name) {
          r[item.address] = item.domain.name;
        }
      }
    }
    return r;
  }

  private async fetchReverseRecords(addresses: string[]): Promise<any> {
    const baseUrl = CONSTANTS.MAINNET ? 'https://api.tezos.domains/graphql' : `https://${CONSTANTS.NETWORK}-api.tezos.domains/graphql`;
    const req = {
      query: `{reverseRecords(where: {address: {in: ${JSON.stringify(addresses)}}}, first: 50) {items {address domain: domain {name}}}}`
    };
    // A request that never ends would keep its addresses pending in LookupService until logout or reload.
    // AbortSignal.timeout is missing in iOS Safari 15, which the browserslist query still includes.
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.REVERSE_RECORDS_TIMEOUT_MS);
    let response: any;
    try {
      const res = await fetch(baseUrl, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json'
        },
        body: JSON.stringify(req),
        signal: controller.signal
      });
      if (!res.ok) {
        throw new Error(`Tezos Domains responded with ${res.status}`);
      }
      response = await res.json();
    } finally {
      clearTimeout(timer);
    }
    if (response.errors?.length) {
      throw new Error('Tezos Domains GraphQL request failed');
    }
    if (!Array.isArray(response.data?.reverseRecords?.items)) {
      throw new Error('Malformed Tezos Domains response');
    }
    return response;
  }
}
