import { TestBed } from '@angular/core/testing';
import { MetadataSource, TzktService } from './tzkt.service';
import { storageMock, contractMetadataBigMapMock, tokenMetadataBigMapMock, contractIpfsMock, tokenIpfsMock, expectedResult } from './tzkt.mock';
import { CONSTANTS } from '../../../../environments/environment';
import { ImplicitAccount, WatchWallet } from '../../wallet/wallet';

describe('TzktService', () => {
  let service: TzktService;

  beforeEach(() => {
    TestBed.configureTestingModule({});
    service = TestBed.inject(TzktService);
  });

  it('distinguishes an unindexed account from a failed account request', async () => {
    const fetchResponse = spyOn(window, 'fetch').and.resolveTo(new Response(null, { status: 204 }));
    await expectAsync(service.accountInfo('tz1Account', [])).toBeResolvedTo({ counter: '', tokens: [] });

    fetchResponse.and.resolveTo(new Response(JSON.stringify({ message: 'Service unavailable' }), { status: 503 }));
    await expectAsync(service.accountInfo('tz1Account', [])).toBeRejected();
    expect(fetchResponse).toHaveBeenCalledTimes(2);
  });

  it('preserves unknown token order and duplicates when checking known metadata', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    const row = (tokenId: string, balance: string) => [balance, contract, tokenId];
    const balances = [row('2', '1'), row('0', '3'), row('1', '5'), row('2', '8')];
    spyOn(window, 'fetch').and.returnValues(Promise.resolve(Response.json({ address, balance: 10, counter: 1 })), Promise.resolve(Response.json(balances)));

    const known = `${contract}:0`;
    const result = await service.accountInfo(address, [known, known]);

    expect(result.unknownTokenIds).toEqual([`${contract}:2`, `${contract}:1`, `${contract}:2`]);
    expect(result.tokens).toEqual([
      { tokenId: known, balance: '3' },
      { tokenId: `${contract}:1`, balance: '5' },
      { tokenId: `${contract}:2`, balance: '1' },
      { tokenId: `${contract}:2`, balance: '8' }
    ]);
  });

  it('reads selected token balance values', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    const fetchResponse = spyOn(window, 'fetch').and.returnValues(
      Promise.resolve(Response.json({ address, balance: 10, counter: 1 })),
      Promise.resolve(Response.json([['3', contract, '0']]))
    );

    const result = await service.accountInfo(address, []);

    expect(result.tokens).toEqual([{ tokenId: `${contract}:0`, balance: '3' }]);
    expect(fetchResponse.calls.argsFor(0)[0]).toContain('/accounts/');
    expect(fetchResponse.calls.argsFor(1)[0]).toContain('select.values=');
  });

  it('keeps large selected balance strings and ignores malformed rows', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    const largeBalance = '123456789012345678901234567890';
    spyOn(window, 'fetch').and.returnValues(
      Promise.resolve(Response.json({ address, balance: 10, counter: 1 })),
      Promise.resolve(
        Response.json([
          [largeBalance, contract, '0'],
          ['1', contract],
          ['2', null, '1']
        ])
      )
    );

    const result = await service.accountInfo(address, []);

    expect(result.tokens).toEqual([{ tokenId: `${contract}:0`, balance: largeBalance }]);
  });

  it('fetches token metadata from TzKT when the balance row has none', async () => {
    const contract = 'KT1TokenContract';
    const metadata = { name: 'Token', symbol: 'TOK', decimals: '6' };
    const fetchResponse = spyOn(window, 'fetch').and.resolveTo(Response.json([[contract, '0', 'fa1.2', metadata]]));

    const result = await service.getTokenMetadata(contract, '0', MetadataSource.TzktOnly);

    expect(result).toEqual(jasmine.objectContaining({ name: 'Token', symbol: 'TOK', decimals: '6', tokenType: 'FA1.2' }));
    expect(fetchResponse.calls.argsFor(0)[0]).toContain('/tokens?contract=');
    expect(fetchResponse.calls.argsFor(0)[0]).toContain('select.values=');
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

  it('rejects a failed token transfer read even when the native operations list is empty', async () => {
    const fetchResponse = spyOn(window, 'fetch').and.returnValues(Promise.resolve(new Response('[]')), Promise.resolve(new Response('[]', { status: 503 })));
    await expectAsync(service.getOperations('tz1Account', [], new WatchWallet())).toBeRejected();
    expect(fetchResponse).toHaveBeenCalledTimes(2);
  });

  it('maps selected token transfer values and transaction lookups', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    spyOn(window, 'fetch').and.returnValues(
      Promise.resolve(Response.json([])),
      Promise.resolve(Response.json([[contract, '0', 'tz1Sender', address, 123, '1000', '2024-01-01T00:00:00Z']])),
      Promise.resolve(Response.json([[123, 'opHash', 'blockHash']]))
    );

    const result = await service.getOperations(address, [], new WatchWallet());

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
