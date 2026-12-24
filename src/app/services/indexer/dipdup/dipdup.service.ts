import { Injectable } from '@angular/core';
import { SubjectService } from '../../subject/subject.service';

@Injectable({
  providedIn: 'root'
})
export class DipDupService {
  private readonly storeKey = 'dipdup';
  private readonly maxTokensReturned = 1000;
  // Around this many contract ids, filtering stops beating the measured optimized unfiltered scan.
  private readonly maxFilteredTokenContracts = 275;
  private readonly requestTimeoutMs = 30000;
  private generation = 0;
  public tokens = new Map<string, any>();
  constructor(private subjectService: SubjectService) {
    this.subjectService.logout.subscribe((loggedOut) => {
      if (loggedOut) {
        this.clear();
      }
    });
    this.rehydrate();
  }
  async fetchTokensMidPrice(tokenContracts?: string[]): Promise<void> {
    const generation = this.generation;
    const contracts = this.normalizeTokenContracts(tokenContracts);
    if (tokenContracts && !contracts.length) {
      return;
    }
    const useUnfilteredScan = !tokenContracts || contracts.length > this.maxFilteredTokenContracts;
    const where = useUnfilteredScan ? '{}' : `{address:{_in:${JSON.stringify(contracts)}}}`;
    const stagedTokens = new Map<string, any>();
    let offset = 0;
    while (true) {
      if (generation !== this.generation) {
        return;
      }
      const rows = await this.fetchTokensMidPricePage(where, offset);
      for (const token of rows) {
        const exchange = token.exchanges?.[0];
        if (!exchange) {
          continue;
        }
        let midPrice = exchange.midPrice;
        if (token.address === 'KT1TjnZYs5CGLbmV6yuW169P8Pnr9BiVwwjz' && token.tokenId === 0) {
          // exception for oXTZ
          midPrice = '1';
        }
        stagedTokens.set(`${token.address}:${token.tokenId}`, Boolean(Number(midPrice)) ? midPrice : '0');
      }
      if (rows.length < this.maxTokensReturned) {
        break;
      }
      offset += this.maxTokensReturned;
    }

    if (generation !== this.generation) {
      return;
    }
    if (useUnfilteredScan) {
      this.tokens = stagedTokens;
    } else {
      const contractSet = new Set(contracts);
      const updatedTokens = new Map<string, any>();
      for (const [key, value] of this.tokens) {
        if (!contractSet.has(key.split(':')[0])) {
          updatedTokens.set(key, value);
        }
      }
      for (const [key, value] of stagedTokens) {
        updatedTokens.set(key, value);
      }
      this.tokens = updatedTokens;
    }
    this.store();
  }

  private async fetchTokensMidPricePage(where: string, offset: number): Promise<any[]> {
    const baseUrl = `https://dex.dipdup.net/v1/graphql`;
    const req = {
      query: `{token(where:${where},order_by:{id:asc},offset:${offset},limit:${this.maxTokensReturned}){address,tokenId,exchanges(where:{_not:{name:{_eq:"lb"}}},order_by:{sharesTotal:desc_nulls_last},limit:1){midPrice}}}`
    };
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), this.requestTimeoutMs);
    let response: any;
    try {
      const httpResponse = await fetch(baseUrl, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json'
        },
        body: JSON.stringify(req),
        signal: controller.signal
      });
      if (httpResponse.ok === false) {
        throw new Error(`DipDup token price query failed with HTTP ${httpResponse.status}`);
      }
      response = await httpResponse.json();
    } finally {
      clearTimeout(timeout);
    }
    if (response?.errors?.length) {
      throw new Error('DipDup token price query returned GraphQL errors');
    }
    if (!Array.isArray(response?.data?.token)) {
      throw new Error('DipDup token price query returned a malformed response');
    }
    return response.data.token;
  }

  private normalizeTokenContracts(tokenContracts?: string[]): string[] {
    if (!tokenContracts) {
      return [];
    }
    return [...new Set(tokenContracts)].filter((contract) => /^KT1[0-9A-Za-z]{33}$/.test(contract)).sort();
  }
  private clear(): void {
    this.generation++;
    this.tokens = new Map<string, any>();
    localStorage.removeItem(this.storeKey);
  }
  store() {
    const obj = Object.fromEntries(this.tokens);
    localStorage.setItem(
      this.storeKey,
      JSON.stringify({
        midPrices: obj
      })
    );
    this.subjectService.refreshTokens.next(null);
  }
  rehydrate() {
    const json = localStorage.getItem(this.storeKey);
    if (json) {
      const parsed = JSON.parse(json);
      if (parsed?.midPrices) {
        for (const key of Object.keys(parsed.midPrices)) {
          this.tokens.set(key, parsed.midPrices[key]);
        }
        this.subjectService.refreshTokens.next(null);
      }
    }
  }
}
