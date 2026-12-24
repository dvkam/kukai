import { LookupService } from './lookup.service';

describe('LookupService', () => {
  const address = 'tz1LTBwr48YYRgsJBuVMPp1YcYuikELexJpG';
  let service: LookupService;
  let wallet: any;
  let walletService: any;
  let tezosDomainsService: any;

  beforeEach(() => {
    wallet = {
      lookups: [],
      getImplicitAccounts: () => [{ address }]
    };
    walletService = {
      wallet,
      storeWallet: jasmine.createSpy('storeWallet')
    };
    tezosDomainsService = {
      getDomainFromAddress: jasmine.createSpy('getDomainFromAddress').and.resolveTo('example.tez')
    };
    service = new LookupService({} as any, {} as any, walletService, {} as any, tezosDomainsService);
  });

  async function flushAsync(): Promise<void> {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }

  it('deduplicates overlapping lookups for the same address', async () => {
    let resolveDomain: (value: string) => void;
    tezosDomainsService.getDomainFromAddress.and.returnValue(
      new Promise((resolve) => {
        resolveDomain = resolve;
      })
    );

    void service.check(address, true);
    void service.check(address, true);
    expect(tezosDomainsService.getDomainFromAddress).toHaveBeenCalledTimes(1);

    resolveDomain('example.tez');
    await flushAsync();
    expect((service as any).pendingLookups[address]).toBeUndefined();
  });

  it('refreshes forced wallet lookups at most once per hour', async () => {
    await service.recheckWalletAddresses(true);
    await flushAsync();
    expect(tezosDomainsService.getDomainFromAddress).toHaveBeenCalledTimes(1);

    await service.recheckWalletAddresses(true);
    await flushAsync();
    expect(tezosDomainsService.getDomainFromAddress).toHaveBeenCalledTimes(1);

    (service as any).walletLookupCheckedAt.set(address, Date.now() - 60 * 60 * 1000);
    await service.recheckWalletAddresses(true);
    await flushAsync();
    expect(tezosDomainsService.getDomainFromAddress).toHaveBeenCalledTimes(2);
  });

  it('retries a failed forced wallet lookup on the next tick', async () => {
    tezosDomainsService.getDomainFromAddress.and.rejectWith(new Error('network offline'));

    await service.recheckWalletAddresses(true);
    await flushAsync();
    expect(tezosDomainsService.getDomainFromAddress).toHaveBeenCalledTimes(1);

    await service.recheckWalletAddresses(true);
    await flushAsync();
    expect(tezosDomainsService.getDomainFromAddress).toHaveBeenCalledTimes(2);
  });

  it('retries every address after a multi-address batch failure', async () => {
    const secondAddress = 'tz1VvsTA2B8uyG38ehPFzRPhQrEerLK22YXN';
    wallet.getImplicitAccounts = () => [{ address }, { address: secondAddress }];
    tezosDomainsService.getDomainFromAddress.and.rejectWith(new Error('network offline'));

    await service.recheckWalletAddresses(true);
    await flushAsync();
    expect(tezosDomainsService.getDomainFromAddress).toHaveBeenCalledTimes(2);
    expect((service as any).pendingLookups[address]).toBeUndefined();
    expect((service as any).pendingLookups[secondAddress]).toBeUndefined();

    await service.recheckWalletAddresses(true);
    await flushAsync();
    expect(tezosDomainsService.getDomainFromAddress).toHaveBeenCalledTimes(4);
  });

  it('does not write an in-flight lookup after clear', async () => {
    let resolveDomain: (value: string) => void;
    tezosDomainsService.getDomainFromAddress.and.returnValue(
      new Promise((resolve) => {
        resolveDomain = resolve;
      })
    );

    void service.check(address, true);
    service.clear();
    resolveDomain('example.tez');
    await flushAsync();

    expect(service.records.length).toBe(0);
    expect((service as any).walletLookupCheckedAt.size).toBe(0);
  });
});
