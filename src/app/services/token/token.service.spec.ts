import { TestBed } from '@angular/core/testing';
import { RouterTestingModule } from '@angular/router/testing';

import { TokenService, TokenResponseType } from './token.service';
import { IndexerService } from '../indexer/indexer.service';

describe('TokenService', () => {
  let service: TokenService;
  let indexerService: IndexerService;
  let response: any = {};

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [RouterTestingModule] });
    spyOn(localStorage.__proto__, 'getItem').and.returnValue(undefined);
    service = TestBed.inject(TokenService);
    (service as any).contracts = {};
    spyOn(service, 'explore').and.callFake(function () {
      return true;
    });
    indexerService = TestBed.inject(IndexerService);
    response = {
      decimals: 0,
      tokenType: 'FA2',
      name: 'Test NFT',
      symbol: 'tzTe',
      uri: 'ipfs://QmTMHwTQhttR5e3R7Kbt2JyqRjrNxE61ENtHGzkp4h6MJD',
      displayUri: 'https://gateway.pinata.cloud/ipfs/QmNYkGR7wb4XLHqTwF8NZKAMpsMUQGqBwfQXr5VcZy75ki'
    };
  });

  it('should be created', () => {
    expect(service).toBeTruthy();
  });

  it('deduplicates forced metadata rechecks already in flight', async () => {
    const tokenId = 'KT1TokenContract:0';
    let resolveMetadata: (value: any) => void;
    const metadataPromise = new Promise((resolve) => {
      resolveMetadata = resolve;
    });
    const getTokenMetadata = spyOn(indexerService, 'getTokenMetadata').and.returnValue(metadataPromise as any);

    await (service as any).searchMetadata(tokenId, true);
    await (service as any).searchMetadata(tokenId, true);

    expect(getTokenMetadata).toHaveBeenCalledTimes(1);
    expect(service.queue).toEqual([]);

    resolveMetadata(response);
    await metadataPromise;
    await Promise.resolve();
  });

  it('reads the portfolio once for tokens it has never seen, but not for explored ones', async () => {
    const ids = Array.from({ length: 12 }, (_, i) => `KT1TokenContract:${i}`);
    const load = spyOn(indexerService, 'loadPortfolioMetadata');
    spyOn(service as any, 'searchMetadata');

    (service as any).exploredIds = {};
    await service.searchAllMetadata(ids, 'tz1Account');
    expect(load).toHaveBeenCalledOnceWith('tz1Account', ids);

    await service.searchAllMetadata(ids.slice(0, 9), 'tz1Account');
    await service.searchAllMetadata(ids);
    (service as any).exploredIds = Object.fromEntries(ids.map((id) => [id, { firstCheck: 0, lastCheck: 0, counter: 5 }]));
    await service.searchAllMetadata(ids, 'tz1Account');
    (service as any).exploredIds = {};
    spyOn(service, 'isKnownTokenId').and.returnValue(true);
    await service.searchAllMetadata(ids, 'tz1Account');
    expect(load).toHaveBeenCalledTimes(1);
  });

  it('releases a finished lookup so that the token can be checked again', async () => {
    const tokenId = 'KT1TokenContract:0';
    const getTokenMetadata = spyOn(indexerService, 'getTokenMetadata').and.resolveTo(null);

    await (service as any).searchMetadata(tokenId, true);
    await new Promise((resolve) => setTimeout(resolve));
    await (service as any).searchMetadata(tokenId, true);

    expect(getTokenMetadata).toHaveBeenCalledTimes(2);
  });

  it('does not re-explore metadata already in flight', async () => {
    const tokenId = 'KT1TokenContract:0';
    const exploreSpy = service.explore as jasmine.Spy;
    exploreSpy.calls.reset();
    let resolveMetadata: (value: any) => void;
    const metadataPromise = new Promise((resolve) => {
      resolveMetadata = resolve;
    });
    spyOn(indexerService, 'getTokenMetadata').and.returnValue(metadataPromise as any);

    await (service as any).searchMetadata(tokenId);
    await (service as any).searchMetadata(tokenId);

    expect(exploreSpy).toHaveBeenCalledTimes(1);

    resolveMetadata(response);
    await metadataPromise;
    await Promise.resolve();
  });
  /* deprecated
  describe('> Search metadata', async () => {
    beforeEach(() => {
      spyOn(indexerService, 'getTokenMetadata').and.callFake(async function () {
        return response;
      });
    });
    it('Valid metadata => inclusion', async (done) => {
      await service.searchMetadata('KT1XXCz59vAzfbvDsNrrmKKuqSFrzQgpUqGM', 0);
      const expectedTokenResponse: TokenResponseType = {
        kind: 'FA2',
        id: 0,
        decimals: 0,
        name: 'Test NFT',
        description: '',
        category: '',
        symbol: 'tzTe',
        contractAddress: 'KT1XXCz59vAzfbvDsNrrmKKuqSFrzQgpUqGM',
        displayUrl: '../../../assets/img/tokens/unknown-token.png',
        nonTransferable: false,
        isBooleanAmount: false
      };
      expect(service.getAsset('KT1XXCz59vAzfbvDsNrrmKKuqSFrzQgpUqGM:0')).toEqual(expectedTokenResponse);
      done();
    });
    it('Metadata with undefined decimals => exclusion', async (done) => {
      response.decimals = undefined;
      await service.searchMetadata('KT1XXCz59vAzfbvDsNrrmKKuqSFrzQgpUqGM', 0);
      expect(service.getAsset('KT1XXCz59vAzfbvDsNrrmKKuqSFrzQgpUqGM:0')).toEqual(null);
      done();
    });
    it('Metadata with no symbol => exclusion', async (done) => {
      response.symbol = null;
      await service.searchMetadata('KT1XXCz59vAzfbvDsNrrmKKuqSFrzQgpUqGM', 0);
      expect(service.getAsset('KT1XXCz59vAzfbvDsNrrmKKuqSFrzQgpUqGM:0')).toEqual(null);
      done();
    });
    it('Metadata with negative decimals => exclusion', async (done) => {
      response.decimals = -1;
      await service.searchMetadata('KT1XXCz59vAzfbvDsNrrmKKuqSFrzQgpUqGM', 0);
      expect(service.getAsset('KT1XXCz59vAzfbvDsNrrmKKuqSFrzQgpUqGM:0')).toEqual(null);
      done();
    });
    it('Metadata with no name => exclusion', async (done) => {
      response.name = null;
      await service.searchMetadata('KT1XXCz59vAzfbvDsNrrmKKuqSFrzQgpUqGM', 0);
      expect(service.getAsset('KT1XXCz59vAzfbvDsNrrmKKuqSFrzQgpUqGM:0')).toEqual(null);
      done();
    });
  });*/
});
