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
});
