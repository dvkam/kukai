import { fakeAsync, TestBed, tick } from '@angular/core/testing';
import { MetadataSource, TzktService } from './tzkt.service';
import { storageMock, contractMetadataBigMapMock, tokenMetadataBigMapMock, contractIpfsMock, tokenIpfsMock, expectedResult } from './tzkt.mock';
import { CONSTANTS } from '../../../../environments/environment';
import { ImplicitAccount, WatchWallet } from '../../wallet/wallet';

function indexedResponse(body: any, level = 1000): Response {
  return Response.json(body, { headers: { 'Tzkt-Level': String(level) } });
}

function accountRows(address: string, activeTokensCount = 1, tokenBalancesCount = 1, tokenTransfersCount = 0): any[] {
  return [[address, 10, 1, 0, 0, null, activeTokensCount, tokenBalancesCount, tokenTransfersCount]];
}

describe('TzktService', () => {
  let service: TzktService;

  beforeEach(() => {
    TestBed.configureTestingModule({});
    service = TestBed.inject(TzktService);
  });

  it('distinguishes an unindexed account from a failed account request', async () => {
    const fetchResponse = spyOn(window, 'fetch').and.resolveTo(indexedResponse([]));
    await expectAsync(service.accountInfo('tz1Account', [])).toBeResolvedTo({ counter: '', tokens: [] });

    fetchResponse.and.resolveTo(new Response(JSON.stringify({ message: 'Service unavailable' }), { status: 503 }));
    await expectAsync(service.accountInfo('tz1Account', [])).toBeRejected();
    expect(fetchResponse).toHaveBeenCalledTimes(2);
  });

  it('does not report an address as unused when the indexer refuses the request', async () => {
    const fetchResponse = spyOn(window, 'fetch').and.resolveTo(Response.json({ code: 429, error: 'Too many requests' }, { status: 429 }));
    await expectAsync(service.isUsedAccount('tz1Account')).toBeRejected();

    fetchResponse.and.resolveTo(Response.json({ type: 'empty', address: 'tz1Account' }));
    await expectAsync(service.isUsedAccount('tz1Account')).toBeResolvedTo(false);
    fetchResponse.and.resolveTo(Response.json({ type: 'user', address: 'tz1Account' }));
    await expectAsync(service.isUsedAccount('tz1Account')).toBeResolvedTo(true);
  });

  it('preserves duplicate token ids when checking known metadata', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    const row = (tokenId: string, balance: string, entrypoint: string | null = null) => [balance, contract, tokenId, 'fa2', entrypoint];
    const balances = [row('2', '1', 'a'), row('0', '3'), row('1', '5'), row('2', '8', 'b')];
    spyOn(window, 'fetch').and.returnValues(
      Promise.resolve(indexedResponse(accountRows(address, 4, 4))),
      Promise.resolve(indexedResponse(balances)),
      Promise.resolve(indexedResponse([]))
    );

    const known = `${contract}:0`;
    const result = await service.accountInfo(address, [known, known]);

    expect(result.unknownTokenIds).toEqual([`${contract}:1`, `${contract}:2`, `${contract}:2`]);
    expect(result.tokens).toEqual([
      { tokenId: known, balance: '3' },
      { tokenId: `${contract}:1`, balance: '5' },
      { tokenId: `${contract}:2`, balance: '1' },
      { tokenId: `${contract}:2`, balance: '8' }
    ]);
  });

  it('reads selected account and token balance values', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    const fetchResponse = spyOn(window, 'fetch').and.returnValues(
      Promise.resolve(indexedResponse(accountRows(address))),
      Promise.resolve(indexedResponse([['3', contract, '0', 'fa2', null]])),
      Promise.resolve(indexedResponse([]))
    );

    const result = await service.accountInfo(address, []);

    expect(result.tokens).toEqual([{ tokenId: `${contract}:0`, balance: '3' }]);
    expect(fetchResponse.calls.argsFor(0)[0]).toContain('/accounts?address=');
    expect(fetchResponse.calls.argsFor(0)[0]).toContain(
      'select.values=address%2Cbalance%2Ccounter%2CstakedBalance%2CunstakedBalance%2Cdelegate%2CactiveTokensCount%2CtokenBalancesCount%2CtokenTransfersCount'
    );
    expect(fetchResponse.calls.argsFor(1)[0]).toContain('select.values=balance%2Ctoken.contract.address%2Ctoken.tokenId%2Ctoken.standard%2Centrypoint');
    expect(fetchResponse.calls.argsFor(2)[0]).toContain(
      'select.values=id%2Cbalance%2Ctoken.contract.address%2Ctoken.tokenId%2Ctoken.standard%2Centrypoint%2ClastLevel'
    );
  });

  it('keeps large selected balance strings and ignores malformed rows', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    const largeBalance = '123456789012345678901234567890';
    spyOn(window, 'fetch').and.returnValues(
      Promise.resolve(indexedResponse(accountRows(address))),
      Promise.resolve(
        indexedResponse([
          [largeBalance, contract, '0', 'fa2', null],
          ['1', contract],
          ['2', null, '1'],
          ['2', contract, null]
        ])
      ),
      Promise.resolve(indexedResponse([]))
    );

    const result = await service.accountInfo(address, []);

    expect(result.tokens).toEqual([{ tokenId: `${contract}:0`, balance: largeBalance }]);
  });

  it('skips token balance requests for accounts with no token rows', async () => {
    const address = 'tz1Account';
    const fetchResponse = spyOn(window, 'fetch').and.resolveTo(indexedResponse(accountRows(address, 0, 0)));

    const result = await service.accountInfo(address, []);

    expect(result.tokens).toEqual([]);
    expect(fetchResponse).toHaveBeenCalledTimes(1);
  });

  it('preserves the baker from a selected delegate object', async () => {
    const address = 'tz1Account';
    const baker = 'tz1Baker';
    spyOn(window, 'fetch').and.resolveTo(indexedResponse([[address, 10, 1, 0, 0, { alias: 'Baker', address: baker, active: true }, 0, 0, 0]]));

    const result = await service.accountInfo(address, []);

    expect(result.delegate).toBe(baker);
  });

  it('applies unfinalized delta rows immediately and removes zero balances', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    let accountLevel = 1000;
    let activeTokensCount = 2;
    let tokenTransfersCount = 10;
    const fetchResponse = spyOn(window, 'fetch').and.callFake((input: any) => {
      const url = String(input);
      if (url.includes('/accounts?')) {
        return Promise.resolve(indexedResponse(accountRows(address, activeTokensCount, 2, tokenTransfersCount), accountLevel));
      }
      if (url.includes('balance.ne=0')) {
        return Promise.resolve(
          indexedResponse(
            [
              ['3', contract, '0', 'fa2', null],
              ['5', contract, '1', 'fa2', null]
            ],
            accountLevel
          )
        );
      }
      if (url.includes('lastLevel.gt=995') && url.includes('lastLevel.le=1000')) {
        return Promise.resolve(indexedResponse([], accountLevel));
      }
      if (url.includes('lastLevel.gt=995') && !url.includes('lastLevel.le=')) {
        expect(url).toContain('sort.asc=id');
        expect(url).not.toContain('balance.ne=0');
        return Promise.resolve(indexedResponse([[11, '0', contract, '1', 'fa2', null, 1008]], accountLevel));
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    const initial = await service.accountInfo(address, []);
    expect(initial.tokens).toEqual([
      { tokenId: `${contract}:0`, balance: '3' },
      { tokenId: `${contract}:1`, balance: '5' }
    ]);

    accountLevel = 1010;
    activeTokensCount = 1;
    tokenTransfersCount = 11;
    const updated = await service.accountInfo(address, []);

    expect(updated.tokens).toEqual([{ tokenId: `${contract}:0`, balance: '3' }]);
    const deltaUrls = fetchResponse.calls
      .allArgs()
      .map((args) => String(args[0]))
      .filter((url) => url.includes('lastLevel.gt='));
    expect(deltaUrls.length).toBe(2);
    expect(deltaUrls[1]).not.toContain('lastLevel.le=');
  });

  it('skips the delta request once transfer count and provisional state are settled', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    let accountLevel = 1000;
    let tokenTransfersCount = 10;
    const fetchResponse = spyOn(window, 'fetch').and.callFake((input: any) => {
      const url = String(input);
      if (url.includes('/accounts?')) {
        return Promise.resolve(indexedResponse(accountRows(address, 1, 1, tokenTransfersCount), accountLevel));
      }
      if (url.includes('balance.ne=0')) {
        return Promise.resolve(indexedResponse([['3', contract, '0', 'fa2', null]], accountLevel));
      }
      if (url.includes('lastLevel.gt=995') || url.includes('lastLevel.gt=1005')) {
        return Promise.resolve(indexedResponse([], accountLevel));
      }
      if (url.includes('lastLevel.gt=1015') && !url.includes('lastLevel.le=')) {
        return Promise.resolve(indexedResponse([[11, '4', contract, '0', 'fa2', null, 1016]], accountLevel));
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    await service.accountInfo(address, []);
    accountLevel = 1010;
    await service.accountInfo(address, []);
    const callsBeforeSettledPoll = fetchResponse.calls.count();
    accountLevel = 1020;
    const result = await service.accountInfo(address, []);

    expect(result.tokens).toEqual([{ tokenId: `${contract}:0`, balance: '3' }]);
    expect(fetchResponse.calls.count()).toBe(callsBeforeSettledPoll + 1);
    expect(fetchResponse.calls.mostRecent().args[0]).toContain('/accounts?');

    accountLevel = 1021;
    tokenTransfersCount = 11;
    const changed = await service.accountInfo(address, []);
    expect(changed.tokens).toEqual([{ tokenId: `${contract}:0`, balance: '4' }]);
  });

  it('runs a final delta when a pending transfer count returns to the stored count', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    let accountLevel = 1000;
    let tokenTransfersCount = 10;
    spyOn(window, 'fetch').and.callFake((input: any) => {
      const url = String(input);
      if (url.includes('/accounts?')) {
        return Promise.resolve(indexedResponse(accountRows(address, 1, 1, tokenTransfersCount), accountLevel));
      }
      if (url.includes('balance.ne=0')) {
        return Promise.resolve(indexedResponse([['3', contract, '0', 'fa2', null]], accountLevel));
      }
      if (url.includes('lastLevel.gt=995') && url.includes('lastLevel.le=1000')) {
        return Promise.resolve(indexedResponse([], accountLevel));
      }
      if (url.includes('lastLevel.gt=995') && !url.includes('lastLevel.le=')) {
        return Promise.resolve(indexedResponse([[11, '4', contract, '0', 'fa2', null, 1008]], accountLevel));
      }
      if (url.includes('lastLevel.gt=1005') && !url.includes('lastLevel.le=')) {
        return Promise.resolve(indexedResponse([[11, '3', contract, '0', 'fa2', null, 1010]], accountLevel));
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    await service.accountInfo(address, []);
    accountLevel = 1010;
    tokenTransfersCount = 11;
    const changed = await service.accountInfo(address, []);
    expect(changed.tokens).toEqual([{ tokenId: `${contract}:0`, balance: '4' }]);

    accountLevel = 1015;
    tokenTransfersCount = 10;
    const healed = await service.accountInfo(address, []);
    expect(healed.tokens).toEqual([{ tokenId: `${contract}:0`, balance: '3' }]);
  });

  it('drops provisional rows replaced by a same-count reorg', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    let accountLevel = 1000;
    spyOn(window, 'fetch').and.callFake((input: any) => {
      const url = String(input);
      if (url.includes('/accounts?')) {
        return Promise.resolve(indexedResponse(accountRows(address, 2, 2, 10), accountLevel));
      }
      if (url.includes('balance.ne=0')) {
        return Promise.resolve(
          indexedResponse(
            [
              ['3', contract, '0', 'fa2', null],
              ['4', contract, '1', 'fa2', null]
            ],
            accountLevel
          )
        );
      }
      if (url.includes('lastLevel.gt=995') && url.includes('lastLevel.le=1000')) {
        return Promise.resolve(indexedResponse([[10, '4', contract, '1', 'fa2', null, 999]], accountLevel));
      }
      if (url.includes('lastLevel.gt=995') && !url.includes('lastLevel.le=')) {
        return Promise.resolve(indexedResponse([[11, '7', contract, '2', 'fa2', null, 1004]], accountLevel));
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    await service.accountInfo(address, []);
    accountLevel = 1010;
    const healed = await service.accountInfo(address, []);

    expect(healed.tokens).toEqual([
      { tokenId: `${contract}:0`, balance: '3' },
      { tokenId: `${contract}:2`, balance: '7' }
    ]);
  });

  it('re-reads provisional rows when the head level has not moved', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    let balance = '4';
    spyOn(window, 'fetch').and.callFake((input: any) => {
      const url = String(input);
      if (url.includes('/accounts?')) {
        return Promise.resolve(indexedResponse(accountRows(address, 1, 1, 10), 1000));
      }
      if (url.includes('balance.ne=0')) {
        return Promise.resolve(indexedResponse([[balance, contract, '0', 'fa2', null]], 1000));
      }
      return Promise.resolve(indexedResponse([[10, balance, contract, '0', 'fa2', null, 999]], 1000));
    });

    await service.accountInfo(address, []);
    balance = '3';
    const healed = await service.accountInfo(address, []);

    expect(healed.tokens).toEqual([{ tokenId: `${contract}:0`, balance: '3' }]);
  });

  it('rejects a full page without a usable last id instead of looping or truncating', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    (service as any).TZKT_TOKEN_QUERY_SIZE = 2;
    for (const lastId of [null, undefined, 11]) {
      let pages = 0;
      const row = (id: any, tokenId: string) => [id, '3', contract, tokenId, 'fa2', null];
      const fetchPage = (input: any) => {
        if (String(input).includes('/accounts?')) {
          return Promise.resolve(indexedResponse(accountRows(address, 4, 4, 10)));
        }
        if (++pages > 3) {
          return Promise.reject(new Error('Endless pagination'));
        }
        return Promise.resolve(indexedResponse([row(11, '0'), row(lastId, '1')]));
      };
      if (jasmine.isSpy(window.fetch)) {
        (window.fetch as jasmine.Spy).and.callFake(fetchPage);
      } else {
        spyOn(window, 'fetch').and.callFake(fetchPage);
      }

      await expectAsync(service.accountInfo(address, [])).toBeRejectedWithError('Invalid token balance page');
    }
  });

  it('keeps provisional rows rewritten after the account response level', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    let accountLevel = 1000;
    let fullScanRequests = 0;
    spyOn(window, 'fetch').and.callFake((input: any) => {
      const url = String(input);
      if (url.includes('/accounts?')) {
        return Promise.resolve(indexedResponse(accountRows(address, 1, 1, 10), accountLevel));
      }
      if (url.includes('balance.ne=0')) {
        fullScanRequests++;
        return Promise.resolve(indexedResponse([['3', contract, '0', 'fa2', null]], accountLevel));
      }
      if (url.includes('lastLevel.gt=995') && url.includes('lastLevel.le=1000')) {
        return Promise.resolve(indexedResponse([[10, '3', contract, '0', 'fa2', null, 999]], 1000));
      }
      if (url.includes('lastLevel.gt=995') && !url.includes('lastLevel.le=')) {
        return Promise.resolve(indexedResponse([[10, '6', contract, '0', 'fa2', null, 1008]], 1008));
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    await service.accountInfo(address, []);
    accountLevel = 1005;
    const result = await service.accountInfo(address, []);

    expect(result.tokens).toEqual([{ tokenId: `${contract}:0`, balance: '6' }]);
    expect(fullScanRequests).toBe(1);
  });

  it('forces a full resync when the account token row count changes', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    let accountLevel = 1000;
    let tokenBalancesCount = 1;
    const balanceRows = [['3', contract, '0', 'fa2', null]];
    spyOn(window, 'fetch').and.callFake((input: any) => {
      const url = String(input);
      if (url.includes('/accounts?')) {
        return Promise.resolve(indexedResponse(accountRows(address, 1, tokenBalancesCount), accountLevel));
      }
      if (url.includes('balance.ne=0')) {
        return Promise.resolve(indexedResponse(balanceRows, accountLevel));
      }
      if (url.includes('lastLevel.gt=')) {
        return Promise.resolve(indexedResponse([], accountLevel));
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    await service.accountInfo(address, []);
    accountLevel = 1010;
    tokenBalancesCount = 2;
    balanceRows.push(['7', contract, '1', 'fa2', null]);
    const result = await service.accountInfo(address, []);

    expect(result.tokens).toEqual([
      { tokenId: `${contract}:0`, balance: '3' },
      { tokenId: `${contract}:1`, balance: '7' }
    ]);
  });

  it('does not cache token scans missing a valid TzKT level', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    let fullScanRequests = 0;
    spyOn(window, 'fetch').and.callFake((input: any) => {
      const url = String(input);
      if (url.includes('/accounts?')) {
        return Promise.resolve(indexedResponse(accountRows(address, 1, 1, 10), 1000));
      }
      if (url.includes('balance.ne=0')) {
        fullScanRequests++;
        return Promise.resolve(Response.json([['3', contract, '0', 'fa2', null]]));
      }
      if (url.includes('lastLevel.gt=')) {
        return Promise.resolve(indexedResponse([], 1000));
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    await service.accountInfo(address, []);
    await service.accountInfo(address, []);

    expect(fullScanRequests).toBe(2);
  });

  it('uses keyset pagination for large token-balance scans', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    (service as any).TZKT_TOKEN_QUERY_SIZE = 2;
    const fullUrls: string[] = [];
    spyOn(window, 'fetch').and.callFake((input: any) => {
      const url = String(input);
      if (url.includes('/accounts?')) {
        return Promise.resolve(indexedResponse(accountRows(address, 3, 3, 10), 1000));
      }
      if (url.includes('balance.ne=0')) {
        fullUrls.push(url);
        if (!url.includes('id.gt=')) {
          return Promise.resolve(
            indexedResponse(
              [
                [11, '3', contract, '0', 'fa2', null],
                [12, '5', contract, '1', 'fa2', null]
              ],
              1000
            )
          );
        }
        return Promise.resolve(indexedResponse([[13, '7', contract, '2', 'fa2', null]], 1000));
      }
      if (url.includes('lastLevel.gt=')) {
        return Promise.resolve(indexedResponse([], 1000));
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    const result = await service.accountInfo(address, []);

    expect(result.tokens).toEqual([
      { tokenId: `${contract}:0`, balance: '3' },
      { tokenId: `${contract}:1`, balance: '5' },
      { tokenId: `${contract}:2`, balance: '7' }
    ]);
    expect(fullUrls.length).toBe(2);
    expect(fullUrls[0]).toContain('sort.asc=id');
    expect(fullUrls[0]).toContain('select.values=id%2Cbalance');
    expect(fullUrls[1]).toContain('id.gt=12');
  });

  it('fetches token metadata from TzKT when the balance row has none', async () => {
    const contract = 'KT1TokenContract';
    const metadata = { name: 'Token', symbol: 'TOK', decimals: '6' };
    const fetchResponse = spyOn(window, 'fetch').and.resolveTo(Response.json([[contract, '0', 'fa1.2', metadata]]));

    const result = await service.getTokenMetadata(contract, '0', MetadataSource.TzktOnly);

    expect(result).toEqual(jasmine.objectContaining({ name: 'Token', symbol: 'TOK', decimals: '6', tokenType: 'FA1.2' }));
    expect(fetchResponse.calls.argsFor(0)[0]).toContain('/tokens?contract=');
    expect(fetchResponse.calls.argsFor(0)[0]).toContain('select.values=contract.address%2CtokenId%2Cstandard%2Cmetadata');
  });

  it('falls back to Taquito when TzKT metadata is incomplete', async () => {
    const contract = 'KT1TokenContract';
    const originalMainnet = CONSTANTS.MAINNET;
    (CONSTANTS as any).MAINNET = true;
    spyOn(window, 'fetch').and.resolveTo(Response.json([[contract, '0', 'fa2', { decimals: '6' }]]));
    const taquitoSpy = spyOn(service, 'getTokenMetadataWithTaquito').and.resolveTo({ name: 'Fallback token', decimals: '6' });

    try {
      const result = await service.getTokenMetadata(contract, '0', MetadataSource.Any);

      expect(taquitoSpy).toHaveBeenCalled();
      expect(result).toEqual(jasmine.objectContaining({ name: 'Fallback token', decimals: '6', tokenType: 'FA2' }));
    } finally {
      (CONSTANTS as any).MAINNET = originalMainnet;
    }
  });

  it('preserves the FA1.2 type when Taquito supplies missing TzKT metadata', async () => {
    const contract = 'KT1TokenContract';
    const originalMainnet = CONSTANTS.MAINNET;
    (CONSTANTS as any).MAINNET = true;
    spyOn(window, 'fetch').and.resolveTo(Response.json([[contract, '0', 'fa1.2', null]]));
    spyOn(service, 'getTokenMetadataWithTaquito').and.resolveTo({ name: 'Fallback token', decimals: '6' });

    try {
      const result = await service.getTokenMetadata(contract, '0', MetadataSource.Any);

      expect(result).toEqual(jasmine.objectContaining({ name: 'Fallback token', tokenType: 'FA1.2' }));
    } finally {
      (CONSTANTS as any).MAINNET = originalMainnet;
    }
  });

  it('preserves a cached FA1.2 type during a Taquito-only recheck', async () => {
    const contract = 'KT1TokenContract';
    const originalMainnet = CONSTANTS.MAINNET;
    (CONSTANTS as any).MAINNET = true;
    service.tokenBalanceCache[`${contract}:0`] = { token: { standard: 'fa1.2' } };
    spyOn(service, 'getTokenMetadataWithTaquito').and.resolveTo({ name: 'Rechecked token', decimals: '6' });

    try {
      const result = await service.getTokenMetadata(contract, '0', MetadataSource.TaquitoOnly);

      expect(result).toEqual(jasmine.objectContaining({ name: 'Rechecked token', tokenType: 'FA1.2' }));
    } finally {
      delete service.tokenBalanceCache[`${contract}:0`];
      (CONSTANTS as any).MAINNET = originalMainnet;
    }
  });

  it('serves many new tokens from one portfolio metadata read and uses each entry once', async () => {
    const contract = 'KT1TokenContract';
    const ids = Array.from({ length: 12 }, (_, i) => `${contract}:${i}`);
    const fetchResponse = spyOn(window, 'fetch').and.callFake((input: any) => {
      const single = new URL(String(input)).searchParams.get('tokenId');
      return Promise.resolve(
        Response.json(
          single
            ? [[contract, single, 'fa2', { name: `Fresh ${single}`, decimals: '0' }]]
            : ids.map((_, i) => [contract, String(i), 'fa1.2', i === 3 ? null : { name: `Token ${i}`, decimals: '6' }])
        )
      );
    });

    service.loadPortfolioMetadata('tz1Account', ids);
    const found = await Promise.all(ids.map((_, i) => service.getTokenMetadata(contract, String(i), MetadataSource.TzktOnly)));

    expect(fetchResponse).toHaveBeenCalledTimes(1);
    expect(found[7]).toEqual(jasmine.objectContaining({ name: 'Token 7', decimals: '6', tokenType: 'FA1.2' }));
    expect(found[3]).toBeNull();

    // A later recheck, for example after a ttl, must not see the old entry.
    const recheck = await service.getTokenMetadata(contract, '7', MetadataSource.TzktOnly);
    expect(recheck).toEqual(jasmine.objectContaining({ name: 'Fresh 7', tokenType: 'FA2' }));
  });

  it('falls back to single lookups when the portfolio metadata read fails', async () => {
    const contract = 'KT1TokenContract';
    const fetchResponse = spyOn(window, 'fetch').and.returnValues(
      Promise.resolve(new Response('{}', { status: 429 })),
      Promise.resolve(Response.json([[contract, '0', 'fa2', { name: 'Token 0', decimals: '0' }]]))
    );

    service.loadPortfolioMetadata('tz1Account', [`${contract}:0`]);

    await expectAsync(service.getTokenMetadata(contract, '0', MetadataSource.TzktOnly)).toBeResolvedTo(jasmine.objectContaining({ name: 'Token 0' }));
    expect(fetchResponse).toHaveBeenCalledTimes(2);
  });

  it('gives up on a stalled metadata lookup and asks only for the requested token', fakeAsync(() => {
    let signal: AbortSignal;
    const fetchResponse = spyOn(window, 'fetch').and.callFake((_: any, init: any) => {
      signal = init.signal;
      return new Promise((_resolve, reject) => signal.addEventListener('abort', () => reject(new Error('aborted'))));
    });
    let result: any = 'pending';
    service.getTokenMetadata('KT1TokenContract', '5', MetadataSource.TzktOnly).then((metadata) => (result = metadata));

    tick(9999);
    expect(result).toBe('pending');
    tick(1);
    expect(signal.aborted).toBeTrue();
    expect(result).toBeNull();
    expect(fetchResponse.calls.argsFor(0)[0]).toContain('/tokens?contract=KT1TokenContract&tokenId=5&');
  }));

  it('returns null when TzKT has no token metadata row', async () => {
    spyOn(window, 'fetch').and.resolveTo(Response.json([]));

    await expectAsync(service.getTokenMetadata('KT1TokenContract', '0', MetadataSource.TzktOnly)).toBeResolvedTo(null);
  });

  it('rejects a failed token transfer read even when the native operations list is empty', async () => {
    const fetchResponse = spyOn(window, 'fetch').and.returnValues(Promise.resolve(new Response('[]')), Promise.resolve(new Response('[]', { status: 503 })));
    await expectAsync(service.getOperations('tz1Account', [], new WatchWallet())).toBeRejected();
    expect(fetchResponse).toHaveBeenCalledTimes(2);
  });

  it('maps selected token transfer values and transaction lookups', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    const fetchResponse = spyOn(window, 'fetch').and.returnValues(
      Promise.resolve(Response.json([])),
      Promise.resolve(Response.json([[contract, '0', 'tz1Sender', address, 123, '1000', '2024-01-01T00:00:00Z']])),
      Promise.resolve(Response.json([[123, 'opHash', 'blockHash']]))
    );

    const result = await service.getOperations(address, [], new WatchWallet());

    expect(fetchResponse.calls.argsFor(1)[0]).toContain(
      'select.values=token.contract.address%2Ctoken.tokenId%2Cfrom.address%2Cto.address%2CtransactionId%2Camount%2Ctimestamp'
    );
    expect(fetchResponse.calls.argsFor(2)[0]).toContain('select.values=id%2Chash%2Cblock');
    expect(result.unknownTokenIds).toEqual([`${contract}:0`]);
    expect(result.operations).toEqual([
      jasmine.objectContaining({
        tokenId: `${contract}:0`,
        amount: '1000',
        hash: 'opHash',
        block: 'blockHash',
        source: { address: 'tz1Sender' },
        destination: { address }
      })
    ]);
  });

  it('maps mint and burn token transfer null addresses', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    spyOn(window, 'fetch').and.returnValues(
      Promise.resolve(Response.json([])),
      Promise.resolve(
        Response.json([
          [contract, '0', null, address, 123, '1000', '2024-01-01T00:00:00Z'],
          [contract, '0', address, null, 124, '500', '2024-01-01T00:01:00Z']
        ])
      ),
      Promise.resolve(
        Response.json([
          [123, 'mintHash', 'mintBlock'],
          [124, 'burnHash', 'burnBlock']
        ])
      )
    );

    const result = await service.getOperations(address, [], new WatchWallet());

    expect(result.operations).toEqual([
      jasmine.objectContaining({ hash: 'burnHash', source: { address }, destination: { address: '' } }),
      jasmine.objectContaining({ hash: 'mintHash', source: { address: undefined }, destination: { address } })
    ]);
  });

  it('returns empty activity for valid operation kinds intentionally filtered by the wallet', async () => {
    const address = 'tz1Account';
    const wallet = new WatchWallet();
    wallet.implicitAccounts.push(new ImplicitAccount(address, ''));
    const returnedOperations = [
      { type: 'transaction', hasInternals: true, target: { address } },
      { type: 'delegation', sender: { address: 'tz1Other' } }
    ];
    spyOn(window, 'fetch').and.returnValues(Promise.resolve(new Response(JSON.stringify(returnedOperations))), Promise.resolve(new Response('[]')));

    await expectAsync(service.getOperations(address, [], wallet)).toBeResolvedTo({ operations: [], unknownTokenIds: [] });
  });

  it('should return token metadata', async () => {
    const contractAddress = 'KT1RhzBigSQWQkEZQpNSyi4abTFm5fpMyihH';
    const bigMapId = { contract: 26006, token: 26009 };
    const tokenCloudUrl = 'https://ipfs.io/ipfs/QmZDycNwSy12vueaPnxuCMFUCHeQieT5wA5yNwqswwFn3V';
    const contractCloudUrl = 'https://ipfs.io/ipfs/QmVBdYhUXmF3QSRSYgoZfvUhLKgW4oCWC6xMzvHzV5TFVA';
    // spyOn(service, 'fetchApi')
    //   .withArgs(`${service.bcd}/contract/${CONSTANTS.NETWORK}/${contractAddress}/storage`)
    //   .and.callFake(async () => JSON.parse(storageMock))
    //   .withArgs(`${service.bcd}/bigmap/${CONSTANTS.NETWORK}/${bigMapId.token}/keys?size=1000`)
    //   .and.callFake(async function () {
    //     return JSON.parse(tokenMetadataBigMapMock);
    //   })
    //   .withArgs(`${service.bcd}/bigmap/${CONSTANTS.NETWORK}/${bigMapId.contract}/keys`)
    //   .and.callFake(async function () {
    //     return JSON.parse(contractMetadataBigMapMock);
    //   })
    //   .withArgs(tokenCloudUrl)
    //   .and.callFake(async function () {
    //     return JSON.parse(tokenIpfsMock);
    //   })
    //   .withArgs(contractCloudUrl)
    //   .and.callFake(async function () {
    //     return JSON.parse(contractIpfsMock);
    //   });
    // expect(await service.getBigMapIds(contractAddress)).toEqual(bigMapId);
    // expect(await service.getTokenMetadataDepricated(contractAddress, 0)).toEqual(expectedResult);
  });
});
