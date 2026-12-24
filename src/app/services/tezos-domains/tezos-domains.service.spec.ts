import { fakeAsync, TestBed, tick } from '@angular/core/testing';

import { TezosDomainsService } from './tezos-domains.service';

describe('TezosDomainsService', () => {
  let service: TezosDomainsService;

  beforeEach(() => {
    TestBed.configureTestingModule({});
    service = TestBed.inject(TezosDomainsService);
    (service as any).unsupportedNetwork = false;
  });

  it('should be created', () => {
    expect(service).toBeTruthy();
  });

  it('deduplicates batched addresses and omits unused domain ids', async () => {
    const response = {
      data: {
        reverseRecords: {
          items: [{ address: 'tz1LTBwr48YYRgsJBuVMPp1YcYuikELexJpG', domain: { name: 'example.tez' } }]
        }
      }
    };
    const fetchSpy = spyOn(window, 'fetch').and.resolveTo({
      ok: true,
      status: 200,
      json: () => Promise.resolve(response)
    } as Response);

    const address = 'tz1LTBwr48YYRgsJBuVMPp1YcYuikELexJpG';
    const first = service.getDomainFromAddress(address);
    const second = service.getDomainFromAddress(address);
    await new Promise((resolve) => setTimeout(resolve, 150));

    await expectAsync(first).toBeResolvedTo('example.tez');
    await expectAsync(second).toBeResolvedTo('example.tez');
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const body = JSON.parse(fetchSpy.calls.mostRecent().args[1].body as string);
    expect(body.query.match(new RegExp(address, 'g'))?.length).toBe(1);
    expect(body.query).toContain('domain: domain {name}');
    expect(body.query).toContain('first: 50');
    expect(body.query).not.toContain('id, name');
  });

  it('chunks batches at the reverse-record page limit', async () => {
    const fetchSpy = spyOn(window, 'fetch').and.callFake((_url: any, init?: RequestInit) => {
      const query = JSON.parse(init?.body as string).query;
      const items = (query.match(/tz1TestAddress\d+/g) ?? []).map((address: string) => ({
        address,
        domain: { name: `${address}.tez` }
      }));
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () => Promise.resolve({ data: { reverseRecords: { items } } })
      } as Response);
    });
    const addresses = Array.from({ length: 51 }, (_, i) => `tz1TestAddress${i}`);

    const result = await service.getDomainFromAddresses(addresses);

    expect(fetchSpy).toHaveBeenCalledTimes(2);
    const bodies = fetchSpy.calls.all().map((call) => JSON.parse(call.args[1].body as string).query);
    expect(bodies.every((query) => query.includes('first: 50'))).toBeTrue();
    expect((bodies[0].match(/tz1TestAddress/g) ?? []).length).toBe(50);
    expect((bodies[1].match(/tz1TestAddress/g) ?? []).length).toBe(1);
    expect(Object.keys(result).length).toBe(51);
    expect(result.tz1TestAddress0).toBe('tz1TestAddress0.tez');
    expect(result.tz1TestAddress50).toBe('tz1TestAddress50.tez');
  });

  it('gives every address its own name whatever the row order and page', async () => {
    const addresses = Array.from({ length: 51 }, (_, i) => `tz1TestAddress${i}`);
    spyOn(window, 'fetch').and.callFake((_url, options) => {
      const asked: string[] = JSON.parse(JSON.parse(options.body as string).query.match(/in: (\[.*?\])/)[1]);
      const items = asked
        .filter((address) => address !== 'tz1TestAddress7')
        .map((address) => ({ address, domain: { name: `${address}.tez` } }))
        .reverse();
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ data: { reverseRecords: { items } } }) } as Response);
    });

    const names = await Promise.all(addresses.map((address) => service.getDomainFromAddress(address)));

    expect(names).toEqual(addresses.map((address) => (address === 'tz1TestAddress7' ? '' : `${address}.tez`)));
  });

  it('rejects every queued lookup when a multi-address batch fails', async () => {
    spyOn(window, 'fetch').and.rejectWith(new Error('network offline'));
    const first = service.getDomainFromAddress('tz1LTBwr48YYRgsJBuVMPp1YcYuikELexJpG');
    const second = service.getDomainFromAddress('tz1VvsTA2B8uyG38ehPFzRPhQrEerLK22YXN');
    const firstResult = expectAsync(first).toBeRejected();
    const secondResult = expectAsync(second).toBeRejected();

    await new Promise((resolve) => setTimeout(resolve, 150));

    await firstResult;
    await secondResult;
  });

  it('rejects HTTP error responses instead of resolving empty names', async () => {
    spyOn(window, 'fetch').and.resolveTo({
      ok: false,
      status: 429,
      json: () => Promise.resolve({})
    } as Response);
    const lookup = service.getDomainFromAddress('tz1LTBwr48YYRgsJBuVMPp1YcYuikELexJpG');
    const result = expectAsync(lookup).toBeRejectedWithError('Tezos Domains responded with 429');

    await new Promise((resolve) => setTimeout(resolve, 150));

    await result;
  });

  it('rejects GraphQL error responses instead of resolving empty names', async () => {
    spyOn(window, 'fetch').and.resolveTo({
      ok: true,
      status: 200,
      json: () => Promise.resolve({ errors: [{ message: 'rate limited' }] })
    } as Response);
    const lookup = service.getDomainFromAddress('tz1LTBwr48YYRgsJBuVMPp1YcYuikELexJpG');
    const result = expectAsync(lookup).toBeRejectedWithError('Tezos Domains GraphQL request failed');

    await new Promise((resolve) => setTimeout(resolve, 150));

    await result;
  });

  it('gives up on a stalled request so the address can be looked up again', fakeAsync(() => {
    spyOn(window, 'fetch').and.callFake(
      (_url, options) => new Promise((_resolve, reject) => options.signal?.addEventListener('abort', () => reject(new Error('aborted'))))
    );
    let failure: Error;
    service.getDomainFromAddress('tz1LTBwr48YYRgsJBuVMPp1YcYuikELexJpG').catch((e) => (failure = e));
    tick(100 + 29999);
    expect(failure).toBeUndefined();
    tick(1);
    expect(failure?.message).toBe('aborted');
  }));
});
