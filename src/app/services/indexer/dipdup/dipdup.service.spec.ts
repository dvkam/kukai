import { TestBed } from '@angular/core/testing';

import { DipDupService } from './dipdup.service';
import { SubjectService } from '../../subject/subject.service';

describe('DipDupService', () => {
  let service: DipDupService;
  const contractA = 'KT1VYsVfmobT7rsMVivvZ4J8i3bPiqz12NaH';
  const contractB = 'KT1K9gCRgaLRFKTErYt1wVxA3Frb9FjasjTV';

  function tokenResponse(address: string, midPrice: number | string) {
    return {
      data: {
        token: [
          {
            address,
            tokenId: 0,
            exchanges: [{ midPrice }]
          }
        ]
      }
    };
  }

  function mockFetch(response: any) {
    return spyOn(window, 'fetch').and.returnValue(
      Promise.resolve({
        json: () => Promise.resolve(response)
      } as any)
    );
  }

  function requestBody(fetchSpy: jasmine.Spy): any {
    return JSON.parse((fetchSpy.calls.mostRecent().args[1] as RequestInit).body as string);
  }

  beforeEach(() => {
    localStorage.clear();
    TestBed.configureTestingModule({});
    service = TestBed.inject(DipDupService);
    service.tokens = new Map<string, any>();
  });

  afterEach(() => {
    localStorage.clear();
  });

  it('should be created', () => {
    expect(service).toBeTruthy();
  });

  it('filters mid-price tokens by held contracts without clearing unrelated cached prices', async () => {
    service.tokens.set('KT1 cached:0', '9');
    const fetchSpy = mockFetch(tokenResponse(contractA, 1.25));

    await service.fetchTokensMidPrice([contractB, contractA, contractA]);

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const query = requestBody(fetchSpy).query;
    expect(query).toContain(`_in:${JSON.stringify([contractA, contractB].sort())}`);
    expect(service.tokens.get(`${contractA}:0`)).toBe(1.25);
    expect(service.tokens.get('KT1 cached:0')).toBe('9');
  });

  it('sends no request for an empty or invalid filtered contract set', async () => {
    const fetchSpy = mockFetch(tokenResponse(contractA, 1));

    await service.fetchTokensMidPrice([]);
    await service.fetchTokensMidPrice(['not-a-contract']);

    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('replaces cached prices for queried contracts even when a filtered scan is empty', async () => {
    service.tokens.set(`${contractA}:0`, '1');
    service.tokens.set(`${contractB}:0`, '2');
    mockFetch({ data: { token: [] } });

    await service.fetchTokensMidPrice([contractA]);

    expect(service.tokens.get(`${contractA}:0`)).toBeUndefined();
    expect(service.tokens.get(`${contractB}:0`)).toBe('2');
  });

  it('clears memory and persisted prices on logout', () => {
    const subjectService = TestBed.inject(SubjectService);
    service.tokens.set(`${contractA}:0`, '1');
    service.store();
    expect(localStorage.getItem('dipdup')).toContain(contractA);

    subjectService.logout.next(true);

    expect(service.tokens.size).toBe(0);
    expect(localStorage.getItem('dipdup')).toBeNull();
    subjectService.logout.next(false);
  });

  it('does not commit an in-flight price scan after logout', async () => {
    const subjectService = TestBed.inject(SubjectService);
    let resolveFetch: (response: any) => void;
    const pendingFetch = new Promise<any>((resolve) => {
      resolveFetch = resolve;
    });
    spyOn(window, 'fetch').and.returnValue(pendingFetch);

    const scan = service.fetchTokensMidPrice([contractA]);
    subjectService.logout.next(true);
    resolveFetch({ json: () => Promise.resolve(tokenResponse(contractA, 2)) });
    await scan;

    expect(service.tokens.size).toBe(0);
    expect(localStorage.getItem('dipdup')).toBeNull();
  });

  it('uses server-side highest-liquidity selection for each token', async () => {
    const fetchSpy = mockFetch(tokenResponse(contractA, 1.25));

    await service.fetchTokensMidPrice([contractA]);

    const query = requestBody(fetchSpy).query;
    expect(query).toContain('order_by:{sharesTotal:desc_nulls_last},limit:1');
    expect(query).toContain('order_by:{id:asc}');
    expect(service.tokens.get(`${contractA}:0`)).toBe(1.25);
  });

  it('rejects GraphQL error responses without updating cached prices', async () => {
    service.tokens.set(`${contractA}:0`, '1');
    mockFetch({ errors: [{ message: 'failed' }] });

    await expectAsync(service.fetchTokensMidPrice([contractA])).toBeRejectedWithError('DipDup token price query returned GraphQL errors');
    expect(service.tokens.get(`${contractA}:0`)).toBe('1');
  });

  it('rejects malformed GraphQL responses without updating cached prices', async () => {
    service.tokens.set(`${contractA}:0`, '1');
    mockFetch({ data: { token: null } });

    await expectAsync(service.fetchTokensMidPrice([contractA])).toBeRejectedWithError('DipDup token price query returned a malformed response');
    expect(service.tokens.get(`${contractA}:0`)).toBe('1');
  });

  it('rejects HTTP errors without updating cached prices', async () => {
    service.tokens.set(`${contractA}:0`, '1');
    spyOn(window, 'fetch').and.returnValue(
      Promise.resolve({
        ok: false,
        status: 503,
        json: () => Promise.resolve({})
      } as any)
    );

    await expectAsync(service.fetchTokensMidPrice([contractA])).toBeRejectedWithError('DipDup token price query failed with HTTP 503');
    expect(service.tokens.get(`${contractA}:0`)).toBe('1');
  });

  it('does not partially commit prices when a later page fails', async () => {
    service.tokens.set(`${contractA}:0`, '1');
    const firstPage = {
      data: {
        token: Array.from({ length: 1000 }, (_, tokenId) => ({
          address: contractA,
          tokenId,
          exchanges: [{ midPrice: 2 }]
        }))
      }
    };
    spyOn(window, 'fetch').and.returnValues(
      Promise.resolve({ json: () => Promise.resolve(firstPage) } as any),
      Promise.resolve({ json: () => Promise.resolve({ data: { token: null } }) } as any)
    );

    await expectAsync(service.fetchTokensMidPrice([contractA])).toBeRejectedWithError('DipDup token price query returned a malformed response');

    expect(service.tokens.get(`${contractA}:0`)).toBe('1');
    expect(service.tokens.size).toBe(1);
  });

  it('commits all pages atomically after pagination succeeds', async () => {
    const firstPage = {
      data: {
        token: Array.from({ length: 1000 }, (_, tokenId) => ({
          address: contractA,
          tokenId,
          exchanges: [{ midPrice: 2 }]
        }))
      }
    };
    const fetchSpy = spyOn(window, 'fetch').and.returnValues(
      Promise.resolve({ json: () => Promise.resolve(firstPage) } as any),
      Promise.resolve({ json: () => Promise.resolve({ data: { token: [] } }) } as any)
    );

    await service.fetchTokensMidPrice([contractA]);

    expect(fetchSpy).toHaveBeenCalledTimes(2);
    expect(requestBody(fetchSpy).query).toContain('offset:1000');
    expect(service.tokens.get(`${contractA}:0`)).toBe(2);
    expect(service.tokens.get(`${contractA}:999`)).toBe(2);
    expect(service.tokens.size).toBe(1000);
  });

  it('overrides the oXTZ mid price', async () => {
    const oxtz = 'KT1TjnZYs5CGLbmV6yuW169P8Pnr9BiVwwjz';
    mockFetch(tokenResponse(oxtz, 0.7));

    await service.fetchTokensMidPrice([oxtz]);

    expect(service.tokens.get(`${oxtz}:0`)).toBe('1');
  });

  it('falls back to the smaller unfiltered scan for very many held contracts', async () => {
    const alphabet = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz';
    const contracts = Array.from(
      { length: 276 },
      (_, index) => `KT1${'1'.repeat(31)}${alphabet[Math.floor(index / alphabet.length)]}${alphabet[index % alphabet.length]}`
    );
    service.tokens.set('KT1 cached:0', '9');
    const fetchSpy = mockFetch(tokenResponse(contractA, 2));

    await service.fetchTokensMidPrice(contracts);

    expect(requestBody(fetchSpy).query).toContain('token(where:{}');
    expect(requestBody(fetchSpy).query).not.toContain('_in:');
    expect(service.tokens.get(`${contractA}:0`)).toBe(2);
    expect(service.tokens.get('KT1 cached:0')).toBeUndefined();
  });

  it('keeps the unfiltered legacy scan behavior of replacing the price map', async () => {
    service.tokens.set('KT1 cached:0', '9');
    const fetchSpy = mockFetch(tokenResponse(contractA, 2));

    await service.fetchTokensMidPrice();

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(requestBody(fetchSpy).query).toContain('token(where:{},order_by:{id:asc},offset:0');
    expect(service.tokens.get(`${contractA}:0`)).toBe(2);
    expect(service.tokens.get('KT1 cached:0')).toBeUndefined();
  });
});
