// suite unit-test frameworks
import { TestBed } from '@angular/core/testing';
import { HttpTestingController, HttpClientTestingModule, TestRequest } from '@angular/common/http/testing';
// class under inspection
import { DelegateService } from './delegate.service';

// class dependencies
import { HttpClientModule } from '@angular/common/http';
import { RouterTestingModule } from '@angular/router/testing';
import { WalletService } from '../wallet/wallet.service';
import { OperationService } from '../operation/operation.service';
import { TranslateLoader, TranslateFakeLoader, TranslateModule, TranslateService } from '@ngx-translate/core';
import { ErrorHandlingService } from '../../services/error-handling/error-handling.service';
import { WalletServiceStub } from '../../../../spec/mocks/wallet.mock';

// class mocks
import { EncryptionService } from '../encryption/encryption.service';
import 'rxjs/add/operator/mergeMap';
import { ImplicitAccount } from '../wallet/wallet';
import { InputValidationService } from '../input-validation/input-validation.service';
import { AppModule } from '../../app.module';
import { CONSTANTS } from '../../../environments/environment';

/**
 * Suite: DelegateService
 * @todo: remove console.log spy, mock operation service calls entirely. it should never be tested.
 */
describe('[ DelegateService ]', () => {
  // class under inspection
  let service: DelegateService;

  // class dependencies
  let walletsrv: WalletService;
  let operationsrv: OperationService;
  let httpMock: HttpTestingController;

  // testing variables
  const nodeurl = 'https://rpc.tezrpc.me/';
  let delegate: string;
  let account: ImplicitAccount;

  let accounts: ImplicitAccount[];
  let networkresponses: any[];

  beforeEach(() => {
    // WalletService mock
    TestBed.configureTestingModule({
      imports: [
        AppModule,
        HttpClientModule,
        HttpClientTestingModule,
        RouterTestingModule,
        TranslateModule.forRoot({
          loader: {
            provide: TranslateLoader,
            useClass: TranslateFakeLoader
          }
        })
      ],
      providers: [DelegateService, WalletService, TranslateService, OperationService, EncryptionService, ErrorHandlingService, InputValidationService]
    });

    service = TestBed.inject(DelegateService);
    walletsrv = TestBed.inject(WalletService);
    operationsrv = TestBed.inject(OperationService);
    httpMock = TestBed.inject(HttpTestingController);

    // create mock empty full wallet
    walletsrv.wallet = new WalletServiceStub().emptyWallet(1);

    accounts = walletsrv.wallet.implicitAccounts;

    networkresponses = [
      {
        manager: 'tz1primary',
        balance: '3310767978478',
        spendable: true,
        delegate: {
          setable: false,
          value: ''
        },
        counter: '10'
      },
      {
        //KT1contract1
        manager: 'tz1primary',
        balance: '110135021478',
        spendable: true,
        delegate: {
          setable: true,
          value: 'tz1primary'
        },
        counter: '10'
      },
      {
        //KT1contract2
        manager: 'tz1primary',
        balance: '767978868',
        spendable: true,
        delegate: {
          setable: true,
          value: 'tz1bakerone'
        },
        counter: '10'
      }
    ];

    account = accounts[0];
    delegate = networkresponses[1].delegate.value;

    // configure spies
    spyOn(walletsrv, 'storeWallet');
    spyOn(operationsrv, 'getDelegate').and.callThrough();
    spyOn(console, 'log'); // remove later
  });

  afterEach(() => {
    httpMock.verify();
  });

  it('should be created', () => {
    expect(service).toBeTruthy();
  });

  /** No longer true after Babylon
	it('should ignore TZ1 accounts', () => {
		service.getDelegate('tz1mockaccount');
		expect(operationsrv.getDelegate).not.toHaveBeenCalled();
	});
	 */

  /** Broken in 1.3.0 update
	it('should get a single delegate', () => {
		service.getDelegate(pkh);
		httpMock.expectOne(nodeurl + '/chains/main/blocks/head/context/contracts/' + pkh).flush( networkresponses[1]);
		expect(walletsrv.wallet.accounts[0].delegate).toEqual(networkresponses[1].delegate.value);
	});
	 */

  it('should add account if accounts[] is empty', () => {
    service.handleDelegateResponse(account, delegate);
    expect(walletsrv.wallet.implicitAccounts[0].delegate).toEqual(delegate);
    expect(walletsrv.storeWallet).toHaveBeenCalled();
  });

  it('should resolve one baker without loading the full list', async () => {
    const originalMainnet = CONSTANTS.MAINNET;
    CONSTANTS.MAINNET = true;
    try {
      const baker = {
        address: 'tz1P6WKJu2rcbxKiKRZHKQKmKrpC9TfW1AwM',
        name: 'TzC - BakeBuddy #1'
      };
      const fetchSpy = spyOn(window, 'fetch').and.resolveTo(
        new Response(JSON.stringify(baker), {
          status: 200,
          headers: { 'Content-Type': 'application/json' }
        })
      );

      const resolved = await service.resolveDelegateByAddress(baker.address);

      expect(fetchSpy).toHaveBeenCalledTimes(1);
      expect(fetchSpy.calls.mostRecent().args[0]).toBe(`${service.bb}/bakers/${baker.address}`);
      expect(resolved).toEqual(baker);
      expect((service as any).delegatesFetch).toBeNull();
    } finally {
      CONSTANTS.MAINNET = originalMainnet;
    }
  });

  it('should dedupe repeated single-baker resolution', async () => {
    const originalMainnet = CONSTANTS.MAINNET;
    CONSTANTS.MAINNET = true;
    try {
      const baker = {
        address: 'tz1P6WKJu2rcbxKiKRZHKQKmKrpC9TfW1AwM',
        name: 'TzC - BakeBuddy #1'
      };
      const fetchSpy = spyOn(window, 'fetch').and.resolveTo(
        new Response(JSON.stringify(baker), {
          status: 200,
          headers: { 'Content-Type': 'application/json' }
        })
      );

      const [first, second] = await Promise.all([service.resolveDelegateByAddress(baker.address), service.resolveDelegateByAddress(baker.address)]);

      expect(fetchSpy).toHaveBeenCalledTimes(1);
      expect(first).toEqual(baker);
      expect(second).toEqual(baker);
      expect(await service.resolveDelegateByAddress(baker.address)).toEqual(baker);
      expect(fetchSpy).toHaveBeenCalledTimes(1);
    } finally {
      CONSTANTS.MAINNET = originalMainnet;
    }
  });

  it('should resolve shadownet bakers locally without a mainnet request', async () => {
    const fetchSpy = spyOn(window, 'fetch');

    const resolved = await service.resolveDelegateByAddress('tz1LHvQWc46rtzVvpKq5QdTcLdzAH1o6YCmU');

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(resolved?.name).toBe('Baking Benjamins');
  });

  it('should lazily load the full baker list once', async () => {
    const originalMainnet = CONSTANTS.MAINNET;
    CONSTANTS.MAINNET = true;
    try {
      const baker = {
        address: 'tz1P6WKJu2rcbxKiKRZHKQKmKrpC9TfW1AwM',
        name: 'TzC - BakeBuddy #1'
      };
      const fetchSpy = spyOn(window, 'fetch').and.callFake(() =>
        Promise.resolve(
          new Response(JSON.stringify([baker]), {
            status: 200,
            headers: { 'Content-Type': 'application/json' }
          })
        )
      );

      service.getDelegates();
      service.getDelegates();
      expect(fetchSpy).toHaveBeenCalledTimes(1);
      await (service as any).delegatesFetch;
      service.getDelegates();

      expect(fetchSpy).toHaveBeenCalledTimes(1);
      expect(service.delegates.value).toEqual([baker]);

      service.getDelegates(true);
      expect(fetchSpy).toHaveBeenCalledTimes(2);
      await (service as any).delegatesFetch;
    } finally {
      CONSTANTS.MAINNET = originalMainnet;
    }
  });

  it('should reload the baker list while a request is stalled and load it again after a failure', async () => {
    const originalMainnet = CONSTANTS.MAINNET;
    CONSTANTS.MAINNET = true;
    try {
      const baker = { address: 'tz1P6WKJu2rcbxKiKRZHKQKmKrpC9TfW1AwM', name: 'TzC - BakeBuddy #1' };
      const fetchSpy = spyOn(window, 'fetch').and.returnValue(new Promise<Response>(() => {}));

      service.getDelegates();
      fetchSpy.and.resolveTo(new Response('', { status: 500 }));
      service.getDelegates(true);
      expect(fetchSpy).toHaveBeenCalledTimes(2);
      await (service as any).delegatesFetch;
      fetchSpy.and.resolveTo(new Response(JSON.stringify([baker]), { status: 200 }));
      service.getDelegates();
      await (service as any).delegatesFetch;

      expect(fetchSpy).toHaveBeenCalledTimes(3);
      expect(service.delegates.value).toEqual([baker]);
    } finally {
      CONSTANTS.MAINNET = originalMainnet;
    }
  });

  it('should ask again after a failed baker lookup but remember an unlisted baker', async () => {
    const originalMainnet = CONSTANTS.MAINNET;
    CONSTANTS.MAINNET = true;
    try {
      const address = 'tz1irJKkXS2DBWkU1NnmFQx1c1L7pbGg4yhk';
      const fetchSpy = spyOn(window, 'fetch').and.resolveTo(new Response('', { status: 500 }));

      expect(await service.resolveDelegateByAddress(address)).toBeNull();
      fetchSpy.and.resolveTo(new Response('null', { status: 200 }));
      expect(await service.resolveDelegateByAddress(address)).toBeNull();
      expect(await service.resolveDelegateByAddress(address)).toBeNull();

      expect(fetchSpy).toHaveBeenCalledTimes(2);
    } finally {
      CONSTANTS.MAINNET = originalMainnet;
    }
  });

  /** Broken in 1.3.0 update
	it('should update all delegates', () => {
		walletsrv.wallet.accounts = accounts;

		spyOn(service, 'getDelegate').and.callThrough();
		spyOn(service, 'handleDelegateResponse').and.callThrough();

		service.getDelegates();

		for(let i = 1; i < walletsrv.wallet.accounts.length; i++ ) {
			httpMock.expectOne(nodeurl + '/chains/main/blocks/head/context/contracts/' + walletsrv.wallet.accounts[i].pkh)
				.flush(networkresponses[i]);
		};

		expect(walletsrv.wallet.accounts[1].delegate).toEqual(networkresponses[1].delegate.value);
		expect(walletsrv.wallet.accounts[2].delegate).toEqual(networkresponses[2].delegate.value);

	});
	 */
});
