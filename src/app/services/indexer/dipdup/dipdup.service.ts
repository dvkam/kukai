import { Injectable } from '@angular/core';
import { SubjectService } from '../../subject/subject.service';

@Injectable({
  providedIn: 'root'
})
export class DipDupService {
  private readonly storeKey = 'dipdup';
  private readonly maxTokensReturned = 1000;
  private readonly requestTimeoutMs = 30000;
  public tokens = new Map<string, any>();
  constructor(private subjectService: SubjectService) {
    this.subjectService.logout.subscribe((loggedOut) => {
      if (loggedOut) {
        this.clear();
      }
    });
    this.rehydrate();
  }
  async fetchTokensMidPrice(tokenContracts?: string[], offset = 0): Promise<void> {
    const contracts = this.normalizeTokenContracts(tokenContracts);
    if (tokenContracts && !contracts.length) {
      return;
    }
    const where = contracts.length ? `{address: {_in: ${JSON.stringify(contracts)}}}` : '{}';
    const baseUrl = `https://dex.dipdup.net/v1/graphql`;
    const req = {
      query: `{
            token(where: ${where} order_by: {id: asc} offset: ${offset} limit: ${this.maxTokensReturned}) {
              address,
              tokenId,
              exchanges(where: {_not: {name: {_eq: "lb"}}} order_by: {sharesTotal: desc_nulls_last} limit: 1) {
                midPrice
              }
      }}`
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
    if (response?.data?.token?.length) {
      if (offset === 0 && !tokenContracts) {
        this.tokens = new Map<string, any>();
      }
      for (const token of response.data.token) {
        const exchange = token.exchanges?.[0];
        if (!exchange) {
          continue;
        }
        if (token.address === 'KT1TjnZYs5CGLbmV6yuW169P8Pnr9BiVwwjz' && token.tokenId === 0) {
          // exception for oXTZ
          exchange.midPrice = '1';
        }
        this.tokens.set(`${token.address}:${token.tokenId}`, Boolean(Number(exchange?.midPrice)) ? exchange?.midPrice : '0');
      }
    }
    if (response?.data?.token?.length >= this.maxTokensReturned) {
      await this.fetchTokensMidPrice(tokenContracts, offset + this.maxTokensReturned);
    } else if (this.tokens.size) {
      this.store();
    }
    return;
  }
  private normalizeTokenContracts(tokenContracts?: string[]): string[] {
    if (!tokenContracts) {
      return [];
    }
    return [...new Set(tokenContracts)].filter((contract) => /^KT1[0-9A-Za-z]{33}$/.test(contract)).sort();
  }
  private clear(): void {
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
