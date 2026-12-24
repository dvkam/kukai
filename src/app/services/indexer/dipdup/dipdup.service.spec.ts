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
    expect(query).toContain(`_in: ${JSON.stringify([contractA, contractB].sort())}`);
    expect(service.tokens.get(`${contractA}:0`)).toBe(1.25);
    expect(service.tokens.get('KT1 cached:0')).toBe('9');
  });

  it('sends no request for an empty or invalid filtered contract set', async () => {
    const fetchSpy = mockFetch(tokenResponse(contractA, 1));

    await service.fetchTokensMidPrice([]);
    await service.fetchTokensMidPrice(['not-a-contract']);

    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('clears memory and persisted prices on logout', () => {
    const subjectService = TestBed.inject(SubjectService);
    service.tokens.set(`${contractA}:0`, '1');
    service.store();
    expect(localStorage.getItem('dipdup')).toContain(contractA);

    subjectService.logout.next(true);

    expect(service.tokens.size).toBe(0);
    expect(localStorage.getItem('dipdup')).toBeNull();
  });

  it('uses server-side highest-liquidity selection for each token', async () => {
    const fetchSpy = mockFetch(tokenResponse(contractA, 1.25));

    await service.fetchTokensMidPrice([contractA]);

    const query = requestBody(fetchSpy).query;
    expect(query).toContain('order_by: {sharesTotal: desc_nulls_last} limit: 1');
    expect(query).toContain('order_by: {id: asc}');
    expect(service.tokens.get(`${contractA}:0`)).toBe(1.25);
  });

  it('rejects GraphQL error responses without updating cached prices', async () => {
    service.tokens.set(`${contractA}:0`, '1');
    mockFetch({ errors: [{ message: 'failed' }] });

    await expectAsync(service.fetchTokensMidPrice([contractA])).toBeRejectedWithError('DipDup token price query returned GraphQL errors');
    expect(service.tokens.get(`${contractA}:0`)).toBe('1');
  });

  it('keeps the unfiltered legacy scan behavior of replacing the price map', async () => {
    service.tokens.set('KT1 cached:0', '9');
    const fetchSpy = mockFetch(tokenResponse(contractA, 2));

    await service.fetchTokensMidPrice();

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(requestBody(fetchSpy).query).toContain('token(where: {} order_by: {id: asc} offset: 0');
    expect(service.tokens.get(`${contractA}:0`)).toBe(2);
    expect(service.tokens.get('KT1 cached:0')).toBeUndefined();
  });
});
