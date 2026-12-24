import { fakeAsync, TestBed, tick } from '@angular/core/testing';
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
    const row = (tokenId: string, balance: string) => [balance, contract, tokenId, 'fa2'];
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
      Promise.resolve(Response.json([['3', contract, '0', 'fa2']]))
    );

    const result = await service.accountInfo(address, []);

    expect(result.tokens).toEqual([{ tokenId: `${contract}:0`, balance: '3' }]);
    expect(fetchResponse.calls.argsFor(0)[0]).toContain('/accounts/');
    expect(fetchResponse.calls.argsFor(1)[0]).toContain('select.values=balance%2Ctoken.contract.address%2Ctoken.tokenId%2Ctoken.standard');
  });

  it('keeps large selected balance strings and ignores malformed rows', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    const largeBalance = '123456789012345678901234567890';
    spyOn(window, 'fetch').and.returnValues(
      Promise.resolve(Response.json({ address, balance: 10, counter: 1 })),
      Promise.resolve(
        Response.json([
          [largeBalance, contract, '0', 'fa2'],
          ['1', contract],
          ['2', null, '1'],
          ['2', contract, null]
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
