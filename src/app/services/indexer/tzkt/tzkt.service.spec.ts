import { TestBed } from '@angular/core/testing';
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

  it('preserves duplicate token ids when checking known metadata', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    const row = (tokenId: string, balance: string, entrypoint: string | null = null) => [balance, contract, tokenId, 'fa2', entrypoint];
    const balances = [row('2', '1', 'a'), row('0', '3'), row('1', '5'), row('2', '8', 'b')];
    spyOn(window, 'fetch').and.returnValues(
      Promise.resolve(indexedResponse(accountRows(address, 4, 4))),
      Promise.resolve(indexedResponse([[900]])),
      Promise.resolve(indexedResponse(balances))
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
      Promise.resolve(indexedResponse([[900]])),
      Promise.resolve(indexedResponse([['3', contract, '0', 'fa2', null]]))
    );

    const result = await service.accountInfo(address, []);

    expect(result.tokens).toEqual([{ tokenId: `${contract}:0`, balance: '3' }]);
    expect(fetchResponse.calls.argsFor(0)[0]).toContain('/accounts?address=');
    expect(fetchResponse.calls.argsFor(0)[0]).toContain(
      'select.values=address%2Cbalance%2Ccounter%2CstakedBalance%2CunstakedBalance%2Cdelegate%2CactiveTokensCount%2CtokenBalancesCount%2CtokenTransfersCount'
    );
    expect(fetchResponse.calls.argsFor(2)[0]).toContain('select.values=balance%2Ctoken.contract.address%2Ctoken.tokenId%2Ctoken.standard%2Centrypoint');
  });

  it('keeps large selected balance strings and ignores malformed rows', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    const largeBalance = '123456789012345678901234567890';
    spyOn(window, 'fetch').and.returnValues(
      Promise.resolve(indexedResponse(accountRows(address))),
      Promise.resolve(indexedResponse([[900]])),
      Promise.resolve(
        indexedResponse([
          [largeBalance, contract, '0', 'fa2', null],
          ['1', contract],
          ['2', null, '1'],
          ['2', contract, null]
        ])
      )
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

  it('applies finalized delta rows and removes zero balances', async () => {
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
      if (url.includes('sort.desc=lastLevel')) {
        return Promise.resolve(indexedResponse([[900]], accountLevel));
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
      if (url.includes('lastLevel.gt=900')) {
        expect(url).toContain('lastLevel.le=1005');
        expect(url).toContain('sort.asc=id');
        expect(url).not.toContain('balance.ne=0');
        return Promise.resolve(indexedResponse([[11, '0', contract, '1', 'fa2', null, 1001]], accountLevel));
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
    expect(fetchResponse.calls.allArgs().filter((args) => String(args[0]).includes('lastLevel.gt=')).length).toBe(1);
  });

  it('skips the delta request when token transfer count is unchanged', async () => {
    const address = 'tz1Account';
    const contract = 'KT1TokenContract';
    let accountLevel = 1000;
    const fetchResponse = spyOn(window, 'fetch').and.callFake((input: any) => {
      const url = String(input);
      if (url.includes('/accounts?')) {
        return Promise.resolve(indexedResponse(accountRows(address, 1, 1, 10), accountLevel));
      }
      if (url.includes('sort.desc=lastLevel')) {
        return Promise.resolve(indexedResponse([[900]], accountLevel));
      }
      if (url.includes('balance.ne=0')) {
        return Promise.resolve(indexedResponse([['3', contract, '0', 'fa2', null]], accountLevel));
      }
      if (url.includes('lastLevel.gt=')) {
        return Promise.resolve(indexedResponse([], accountLevel));
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    await service.accountInfo(address, []);
    accountLevel = 1010;
    const result = await service.accountInfo(address, []);

    expect(result.tokens).toEqual([{ tokenId: `${contract}:0`, balance: '3' }]);
    expect(fetchResponse).toHaveBeenCalledTimes(4);
    expect(fetchResponse.calls.allArgs().some((args) => String(args[0]).includes('lastLevel.gt='))).toBeFalse();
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
      if (url.includes('sort.desc=lastLevel')) {
        return Promise.resolve(indexedResponse([[900]], accountLevel));
      }
      if (url.includes('balance.ne=0')) {
        return Promise.resolve(indexedResponse([['3', contract, '0', 'fa2', null]], accountLevel));
      }
      if (url.includes('lastLevel.gt=900')) {
        return Promise.resolve(indexedResponse([[11, '4', contract, '0', 'fa2', null, 1001]], accountLevel));
      }
      if (url.includes('lastLevel.gt=1005')) {
        expect(url).toContain('lastLevel.le=1010');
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
      if (url.includes('sort.desc=lastLevel')) {
        return Promise.resolve(indexedResponse([[900]], accountLevel));
      }
      if (url.includes('balance.ne=0')) {
        return Promise.resolve(indexedResponse(balanceRows, accountLevel));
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
