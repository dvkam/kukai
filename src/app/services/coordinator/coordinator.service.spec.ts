// suite unit-test frameworks
import { TestBed } from '@angular/core/testing';
import { RouterTestingModule } from '@angular/router/testing';
import { HttpTestingController, HttpClientTestingModule, TestRequest } from '@angular/common/http/testing';

// class under inspection
import { CoordinatorService } from './coordinator.service';

// class dependencies
import { HttpClientModule } from '@angular/common/http';
import { WalletService } from '../wallet/wallet.service';
import { OperationService } from '../operation/operation.service';
import { TranslateLoader, TranslateFakeLoader, TranslateModule, TranslateService } from '@ngx-translate/core';
import { ErrorHandlingService } from '../../services/error-handling/error-handling.service';

// class mocks
import { EncryptionService } from '../encryption/encryption.service';
import 'rxjs/add/operator/mergeMap';
import { of, throwError } from 'rxjs';

import { MessageService } from '../message/message.service';
import { TzrateService } from '../tzrate/tzrate.service';
import { AppModule } from '../../app.module';
import { AppComponent } from '../../app.component';
import { ActivityService } from '../activity/activity.service';
import { BalanceService } from '../balance/balance.service';
import { DelegateService } from '../delegate/delegate.service';
import { InputValidationService } from '../input-validation/input-validation.service';
import { KukaiService } from '../kukai/kukai.service';
import { DipDupService } from '../indexer/dipdup/dipdup.service';

/**
 * Suite: CoordinatorService
 */
describe('[ Coordinator ]', () => {
  // class under inspection
  let service: CoordinatorService;

  // class dependencies
  /*let walletsrv: WalletService;
	let operationsrv: OperationService;*/
  let httpMock: HttpTestingController;

  // testing variables
  const nodeurl = 'https://rpc.tezrpc.me/';
  /*let pkh: string;

	let accounts: Account[];
	let networkresponses: any[];*/

  beforeEach(() => {
    // WalletService mock
    TestBed.configureTestingModule({
      imports: [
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
      providers: [
        ActivityService,
        WalletService,
        EncryptionService,
        ErrorHandlingService,
        BalanceService,
        DelegateService,
        TzrateService,
        MessageService,
        OperationService,
        CoordinatorService,
        AppModule,
        AppComponent,
        InputValidationService,
        KukaiService
      ]
    });

    service = TestBed.inject(CoordinatorService);
    spyOn(service as any, 'isDipDupEnabled').and.returnValue(true);
    httpMock = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    httpMock.verify();
  });

  it('should be created', () => {
    expect(service).toBeTruthy();
  });

  it('records a transfer to an own account whose activity never loaded', () => {
    const sender = { address: 'tz1Sender', activities: [] };
    const receiver = { address: 'tz1Receiver', activities: null };
    (TestBed.inject(WalletService) as any).wallet = { getAccount: (address: string) => [sender, receiver].find((account) => account.address === address) };

    service.addUnconfirmedOperations('tz1Sender', { opHash: 'op', transactions: [{ amount: '1', destination: 'tz1Receiver' }] });

    expect(sender.activities.length).toBe(1);
    expect(receiver.activities).toBeNull();
  });

  it('keeps discover out of the background price scheduler', () => {
    const internals = service as any;
    spyOn(internals.signalService, 'init');
    spyOn(internals.tzrateService, 'getTzrate');
    spyOn(internals.dipdupService, 'fetchTokensMidPrice');
    spyOn(internals.lookupService, 'recheckWalletAddresses');
    const fetchExploreData = spyOn(internals.kukaiService, 'fetchExploreData');
    const fetchDiscoverItems = spyOn(internals.kukaiService, 'fetchDiscoverItems');

    service.startXTZ();

    expect(fetchExploreData).toHaveBeenCalledTimes(1);
    expect(fetchDiscoverItems).not.toHaveBeenCalled();
    internals.tzrateInterval.unsubscribe();
    internals.tzrateInterval = null;
  });

  it('keeps inactive accounts on the long polling cadence', async () => {
    jasmine.clock().install();
    const address = 'tz1InactiveAccount';
    const walletService = TestBed.inject(WalletService);
    const activityService = TestBed.inject(ActivityService);
    (walletService as any).wallet = {
      getAccounts: () => [],
      getAccount: () => undefined
    };
    const updateTransactions = spyOn(activityService, 'updateTransactions').and.returnValue(of({ upToDate: true, balance: 0 } as any));

    try {
      await service.start(address, service.longDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(1);

      jasmine.clock().tick(service.defaultDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(1);

      jasmine.clock().tick(service.longDelayActivity - service.defaultDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(2);
    } finally {
      service.stop(address);
      jasmine.clock().uninstall();
    }
  });

  it('refreshes an account at once when it becomes active after a long pause', async () => {
    jasmine.clock().install();
    jasmine.clock().mockDate();
    const address = 'tz1InactiveAccount';
    const walletService = TestBed.inject(WalletService);
    const activityService = TestBed.inject(ActivityService);
    (walletService as any).wallet = {
      getAccounts: () => [],
      getAccount: () => undefined
    };
    const updateTransactions = spyOn(activityService, 'updateTransactions').and.returnValue(of({ upToDate: true, balance: 0 } as any));

    try {
      await service.start(address, service.longDelayActivity);
      jasmine.clock().tick(service.longDelayActivity - 1000);
      expect(updateTransactions).toHaveBeenCalledTimes(1);

      await service.start(address, service.defaultDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(2);

      // Its data is fresh now, so switching back and forth sends nothing.
      await service.start(address, service.longDelayActivity);
      await service.start(address, service.defaultDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(2);

      // One second before the active cadence is due it is still fresh, at the cadence it is not.
      await service.start(address, service.longDelayActivity);
      jasmine.clock().tick(service.defaultDelayActivity - 1000);
      await service.start(address, service.defaultDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(2);
      await service.start(address, service.longDelayActivity);
      jasmine.clock().tick(1000);
      await service.start(address, service.defaultDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(3);
    } finally {
      service.stop(address);
      jasmine.clock().uninstall();
    }
  });

  it('switches base cadences while an account is up to date', async () => {
    jasmine.clock().install();
    const address = 'tz1InactiveAccount';
    const walletService = TestBed.inject(WalletService);
    const activityService = TestBed.inject(ActivityService);
    (walletService as any).wallet = {
      getAccounts: () => [],
      getAccount: () => undefined
    };
    const updateTransactions = spyOn(activityService, 'updateTransactions').and.returnValue(of({ upToDate: true, balance: 0 } as any));

    try {
      await service.start(address, service.longDelayActivity);
      await service.start(address, service.defaultDelayActivity);
      jasmine.clock().tick(service.defaultDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(2);

      await service.start(address, service.longDelayActivity);
      jasmine.clock().tick(service.defaultDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(2);

      jasmine.clock().tick(service.longDelayActivity - service.defaultDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(3);
    } finally {
      service.stop(address);
      jasmine.clock().uninstall();
    }
  });

  it('does not reset an inactive timer when its cadence is unchanged', async () => {
    jasmine.clock().install();
    const address = 'tz1InactiveAccount';
    const walletService = TestBed.inject(WalletService);
    const activityService = TestBed.inject(ActivityService);
    (walletService as any).wallet = {
      getAccounts: () => [],
      getAccount: () => undefined
    };
    const updateTransactions = spyOn(activityService, 'updateTransactions').and.returnValue(of({ upToDate: true, balance: 0 } as any));

    try {
      await service.start(address, service.longDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(1);

      jasmine.clock().tick(60000);
      await service.start(address, service.longDelayActivity);
      jasmine.clock().tick(60000);

      expect(updateTransactions).toHaveBeenCalledTimes(2);
    } finally {
      service.stop(address);
      jasmine.clock().uninstall();
    }
  });

  it('applies a changed base cadence after a refresh completes', async () => {
    jasmine.clock().install();
    const address = 'tz1InactiveAccount';
    const walletService = TestBed.inject(WalletService);
    const activityService = TestBed.inject(ActivityService);
    (walletService as any).wallet = {
      getAccounts: () => [],
      getAccount: () => undefined
    };
    const updateTransactions = spyOn(activityService, 'updateTransactions').and.returnValues(
      of({ upToDate: false, balance: 0 } as any),
      of({ upToDate: false, balance: 0 } as any),
      of({ upToDate: true, balance: 0 } as any),
      of({ upToDate: true, balance: 0 } as any)
    );

    try {
      await service.start(address, service.longDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(1);

      await service.start(address, service.defaultDelayActivity);
      jasmine.clock().tick(service.shortDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(2);

      jasmine.clock().tick(service.shortDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(3);

      jasmine.clock().tick(service.defaultDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(4);
    } finally {
      service.stop(address);
      jasmine.clock().uninstall();
    }
  });

  it('restores the long polling cadence after a short refresh state', async () => {
    jasmine.clock().install();
    const address = 'tz1InactiveAccount';
    const walletService = TestBed.inject(WalletService);
    const activityService = TestBed.inject(ActivityService);
    (walletService as any).wallet = {
      getAccounts: () => [],
      getAccount: () => undefined
    };
    const updateTransactions = spyOn(activityService, 'updateTransactions').and.returnValues(
      of({ upToDate: false, balance: 0 } as any),
      of({ upToDate: true, balance: 0 } as any),
      of({ upToDate: true, balance: 0 } as any)
    );

    try {
      await service.start(address, service.longDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(1);

      jasmine.clock().tick(service.shortDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(2);

      jasmine.clock().tick(service.defaultDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(2);

      jasmine.clock().tick(service.longDelayActivity - service.defaultDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(3);
    } finally {
      service.stop(address);
      jasmine.clock().uninstall();
    }
  });

  it('backs off to the base cadence after refresh errors', async () => {
    jasmine.clock().install();
    const address = 'tz1InactiveAccount';
    const walletService = TestBed.inject(WalletService);
    const activityService = TestBed.inject(ActivityService);
    (walletService as any).wallet = {
      getAccounts: () => [],
      getAccount: () => undefined
    };
    const updateTransactions = spyOn(activityService, 'updateTransactions').and.returnValues(
      of({ upToDate: false, balance: 0 } as any),
      throwError(new Error('indexer unavailable')),
      of({ upToDate: true, balance: 0 } as any)
    );

    try {
      await service.start(address, service.longDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(1);

      jasmine.clock().tick(service.shortDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(2);

      jasmine.clock().tick(service.shortDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(2);

      jasmine.clock().tick(service.longDelayActivity - service.shortDelayActivity);
      expect(updateTransactions).toHaveBeenCalledTimes(3);
    } finally {
      service.stop(address);
      jasmine.clock().uninstall();
    }
  });

  it('refreshes DipDup prices only for held token contracts', () => {
    const walletService = TestBed.inject(WalletService);
    const dipdupService = TestBed.inject(DipDupService);
    const contractA = 'KT1VYsVfmobT7rsMVivvZ4J8i3bPiqz12NaH';
    const contractB = 'KT1K9gCRgaLRFKTErYt1wVxA3Frb9FjasjTV';
    const fetchPrices = spyOn(dipdupService, 'fetchTokensMidPrice').and.returnValue(Promise.resolve());
    (walletService as any).wallet = {
      getAccounts: () => [
        {
          getTokenBalances: () => [{ tokenId: `${contractA}:0` }, { tokenId: `${contractB}:3` }]
        }
      ]
    };

    (service as any).refreshDipDupPrices(true);

    expect(fetchPrices).toHaveBeenCalledTimes(1);
    expect(fetchPrices.calls.mostRecent().args[0].sort()).toEqual([contractA, contractB].sort());
  });

  it('skips DipDup refreshes when the wallet holds no tokens', () => {
    const walletService = TestBed.inject(WalletService);
    const dipdupService = TestBed.inject(DipDupService);
    const fetchPrices = spyOn(dipdupService, 'fetchTokensMidPrice').and.returnValue(Promise.resolve());
    (walletService as any).wallet = {
      getAccounts: () => [{ getTokenBalances: () => [] }]
    };

    (service as any).refreshDipDupPrices(true);

    expect(fetchPrices).not.toHaveBeenCalled();
  });

  it('fetches newly discovered token contracts without repeating unchanged non-forced refreshes', async () => {
    const walletService = TestBed.inject(WalletService);
    const dipdupService = TestBed.inject(DipDupService);
    const contractA = 'KT1VYsVfmobT7rsMVivvZ4J8i3bPiqz12NaH';
    const contractB = 'KT1K9gCRgaLRFKTErYt1wVxA3Frb9FjasjTV';
    const tokens = [{ tokenId: `${contractA}:0` }];
    const fetchPrices = spyOn(dipdupService, 'fetchTokensMidPrice').and.returnValue(Promise.resolve());
    (walletService as any).wallet = {
      getAccounts: () => [{ getTokenBalances: () => tokens }]
    };

    (service as any).refreshDipDupPrices(true);
    await Promise.resolve();
    (service as any).refreshDipDupPrices();
    expect(fetchPrices).toHaveBeenCalledTimes(1);

    tokens.push({ tokenId: `${contractB}:0` });
    (service as any).refreshDipDupPrices();

    expect(fetchPrices).toHaveBeenCalledTimes(2);
    expect(fetchPrices.calls.mostRecent().args[0]).toEqual([contractB]);
  });

  it('queues a refresh for contracts discovered while another price refresh is in flight', async () => {
    const walletService = TestBed.inject(WalletService);
    const dipdupService = TestBed.inject(DipDupService);
    const contractA = 'KT1VYsVfmobT7rsMVivvZ4J8i3bPiqz12NaH';
    const contractB = 'KT1K9gCRgaLRFKTErYt1wVxA3Frb9FjasjTV';
    const tokens = [{ tokenId: `${contractA}:0` }];
    let resolveFirst: () => void;
    const firstRefresh = new Promise<void>((resolve) => {
      resolveFirst = resolve;
    });
    const fetchPrices = spyOn(dipdupService, 'fetchTokensMidPrice').and.returnValues(firstRefresh, Promise.resolve());
    (walletService as any).wallet = {
      getAccounts: () => [{ getTokenBalances: () => tokens }]
    };

    (service as any).refreshDipDupPrices(true);
    tokens.push({ tokenId: `${contractB}:0` });
    (service as any).refreshDipDupPrices();
    expect(fetchPrices).toHaveBeenCalledTimes(1);

    resolveFirst();
    await firstRefresh;
    await Promise.resolve();
    await Promise.resolve();

    expect(fetchPrices).toHaveBeenCalledTimes(2);
    expect(fetchPrices.calls.mostRecent().args[0]).toEqual([contractB]);
  });

  it('refetches a sold contract immediately when it is reacquired', async () => {
    const walletService = TestBed.inject(WalletService);
    const dipdupService = TestBed.inject(DipDupService);
    const contractA = 'KT1VYsVfmobT7rsMVivvZ4J8i3bPiqz12NaH';
    const tokens = [{ tokenId: `${contractA}:0` }];
    const fetchPrices = spyOn(dipdupService, 'fetchTokensMidPrice').and.returnValue(Promise.resolve());
    (walletService as any).wallet = {
      getAccounts: () => [{ getTokenBalances: () => tokens }]
    };

    (service as any).refreshDipDupPrices(true);
    await Promise.resolve();
    await Promise.resolve();
    expect(fetchPrices).toHaveBeenCalledTimes(1);

    tokens.pop();
    (service as any).refreshDipDupPrices(true);
    tokens.push({ tokenId: `${contractA}:0` });
    (service as any).refreshDipDupPrices();

    expect(fetchPrices).toHaveBeenCalledTimes(2);
    expect(fetchPrices.calls.mostRecent().args[0]).toEqual([contractA]);
  });

  it('ignores an in-flight price refresh that completes after stopAll', async () => {
    const walletService = TestBed.inject(WalletService);
    const dipdupService = TestBed.inject(DipDupService);
    const contractA = 'KT1VYsVfmobT7rsMVivvZ4J8i3bPiqz12NaH';
    let resolveFirst: () => void;
    const firstRefresh = new Promise<void>((resolve) => {
      resolveFirst = resolve;
    });
    const fetchPrices = spyOn(dipdupService, 'fetchTokensMidPrice').and.returnValues(firstRefresh, Promise.resolve());
    (walletService as any).wallet = {
      getAccounts: () => [{ getTokenBalances: () => [{ tokenId: `${contractA}:0` }] }]
    };

    (service as any).refreshDipDupPrices(true);
    expect(fetchPrices).toHaveBeenCalledTimes(1);
    service.stopAll();
    resolveFirst();
    await firstRefresh;
    await Promise.resolve();
    await Promise.resolve();

    expect(fetchPrices).toHaveBeenCalledTimes(1);

    (service as any).refreshDipDupPrices(true);

    expect(fetchPrices).toHaveBeenCalledTimes(2);
  });

  it('retries a failed price request after a pause, not on every account poll', async () => {
    const walletService = TestBed.inject(WalletService);
    const dipdupService = TestBed.inject(DipDupService);
    const contractA = 'KT1VYsVfmobT7rsMVivvZ4J8i3bPiqz12NaH';
    const consoleError = spyOn(console, 'error');
    const fetchPrices = spyOn(dipdupService, 'fetchTokensMidPrice').and.returnValues(Promise.reject(new Error('DipDup unavailable')), Promise.resolve());
    (walletService as any).wallet = {
      getAccounts: () => [{ getTokenBalances: () => [{ tokenId: `${contractA}:0` }] }]
    };

    const now = Date.now();
    const clock = spyOn(Date, 'now').and.returnValue(now);
    (service as any).refreshDipDupPrices(true);
    await Promise.resolve();
    await Promise.resolve();
    (service as any).refreshDipDupPrices();

    expect(consoleError).toHaveBeenCalled();
    expect(fetchPrices).toHaveBeenCalledTimes(1);

    clock.and.returnValue(now + 60000);
    (service as any).refreshDipDupPrices();
    expect(fetchPrices).toHaveBeenCalledTimes(2);
  });
});
