import { TestBed } from '@angular/core/testing';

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
    expect(body.query).not.toContain('id, name');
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
});
