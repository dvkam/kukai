import { CommonModule } from '@angular/common';
import { NO_ERRORS_SCHEMA } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { FormsModule } from '@angular/forms';
import { Subject } from 'rxjs';
import { ConfirmSendComponent } from './send-confirmation.component';
import { ModalComponent } from '../../modal.component';
import { WalletDialogDirective } from '../../wallet-dialog.directive';
import { WalletService } from '../../../../services/wallet/wallet.service';
import { OperationService } from '../../../../services/operation/operation.service';
import { CoordinatorService } from '../../../../services/coordinator/coordinator.service';
import { InputValidationService } from '../../../../services/input-validation/input-validation.service';
import { LedgerService } from '../../../../services/ledger/ledger.service';
import { EstimateService } from '../../../../services/estimate/estimate.service';
import { MessageService } from '../../../../services/message/message.service';
import { TokenService } from '../../../../services/token/token.service';
import { TokenBalancesService } from '../../../../services/token-balances/token-balances.service';
import { TranslateService } from '@ngx-translate/core';
import { LookupService } from '../../../../services/lookup/lookup.service';
import { TezosDomainsService } from '../../../../services/tezos-domains/tezos-domains.service';
import { TzktService } from '../../../../services/indexer/tzkt/tzkt.service';
import { SubjectService } from '../../../../services/subject/subject.service';

describe('ConfirmSendComponent', () => {
  let transfer$: Subject<any>;
  let resolveKeys!: (keys: any) => void;
  let messageService: {
    spinnerOn: boolean;
    startSpinner: jasmine.Spy;
    stopSpinner: jasmine.Spy;
    addError: jasmine.Spy;
  };

  beforeEach(async () => {
    ModalComponent.currentModel.next({ name: '', data: null });
    transfer$ = new Subject<any>();
    messageService = {
      spinnerOn: false,
      startSpinner: jasmine.createSpy('startSpinner').and.callFake(() => {
        messageService.spinnerOn = true;
      }),
      stopSpinner: jasmine.createSpy('stopSpinner').and.callFake(() => {
        messageService.spinnerOn = false;
      }),
      addError: jasmine.createSpy('addError')
    };

    await TestBed.configureTestingModule({
      imports: [CommonModule, FormsModule, WalletDialogDirective],
      declarations: [ConfirmSendComponent],
      schemas: [NO_ERRORS_SCHEMA],
      providers: [
        {
          provide: WalletService,
          useValue: {
            wallet: { XTZrate: 1 },
            isPwdWallet: () => true,
            isLedgerWallet: () => false,
            isWatchWallet: () => false,
            addressExists: () => false,
            getKeys: () => new Promise((resolve) => (resolveKeys = resolve))
          }
        },
        { provide: OperationService, useValue: { transfer: () => transfer$.asObservable(), broadcast: () => transfer$.asObservable() } },
        { provide: CoordinatorService, useValue: { boost: jasmine.createSpy('boost').and.resolveTo(undefined) } },
        { provide: InputValidationService, useValue: { fee: () => true } },
        { provide: LedgerService, useValue: {} },
        { provide: EstimateService, useValue: { storageCostPerByte: '250' } },
        { provide: MessageService, useValue: messageService },
        { provide: TokenService, useValue: { getAsset: () => null, formatAmount: (_t: any, a: any) => String(a) } },
        { provide: TokenBalancesService, useValue: { isNFT: () => false } },
        { provide: TranslateService, useValue: { instant: (k: string) => k } },
        { provide: LookupService, useValue: { resolve: () => ({ name: '' }) } },
        { provide: TezosDomainsService, useValue: {} },
        { provide: TzktService, useValue: {} },
        { provide: SubjectService, useValue: { beaconResponse: new Subject<boolean>() } }
      ]
    }).compileComponents();
  });

  afterEach(() => {
    ModalComponent.currentModel.next({ name: '', data: null });
  });

  function openConfirmDialog(fixture: any): HTMLDialogElement {
    const component = fixture.componentInstance as ConfirmSendComponent;
    component.activeAccount = { address: 'tz1Source', pkh: 'tz1Source' } as any;
    component.transactions = [{ destination: 'tz1Dest', amount: 1, fee: '0.001', gasLimit: '1000', storageLimit: '0' } as any];
    component.open(null);
    fixture.detectChanges();
    return fixture.nativeElement.querySelector('dialog') as HTMLDialogElement;
  }

  it('wraps initial Shift+Tab from the focused heading to the last focusable control instead of leaving the dialog', () => {
    const fixture = TestBed.createComponent(ConfirmSendComponent);
    fixture.detectChanges();
    const dialog = openConfirmDialog(fixture);
    const heading = dialog.querySelector('#confirm-send-title') as HTMLHeadingElement;
    const confirmButton = dialog.querySelector('button.confirm') as HTMLButtonElement;

    expect(document.activeElement).toBe(heading);

    const shiftTab = new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true, cancelable: true });
    heading.dispatchEvent(shiftTab);

    expect(shiftTab.defaultPrevented).toBeTrue();
    expect(document.activeElement).toBe(confirmButton);
  });

  it('blocks Escape/Close dismissal while signing or broadcasting is in flight so opHash is never preceded by null', async () => {
    const fixture = TestBed.createComponent(ConfirmSendComponent);
    const component = fixture.componentInstance;
    const emitted: any[] = [];
    component.operationResponse.subscribe((val) => emitted.push(val));
    fixture.detectChanges();

    const dialog = openConfirmDialog(fixture);
    component.password = 'secret';
    const injectPromise = component.inject();

    // Attempt Escape and Close while getKeys() is still awaiting.
    dialog.dispatchEvent(new Event('cancel', { cancelable: true }));
    (dialog.querySelector('button.close') as HTMLButtonElement).click();
    fixture.detectChanges();

    expect(dialog.open).toBeTrue();
    expect(emitted).toEqual([]);

    resolveKeys({ sk: 'edsk', pk: 'edpk', pkh: 'tz1Source' });
    await injectPromise;

    transfer$.next({ success: true, payload: { opHash: 'ooTestHash' } });
    await Promise.resolve();
    await Promise.resolve();

    expect(emitted).toEqual(['ooTestHash']);
  });

  it('emits null rejection exactly once when dismissed via Escape while idle', () => {
    const fixture = TestBed.createComponent(ConfirmSendComponent);
    const component = fixture.componentInstance;
    const emitted: any[] = [];
    component.operationResponse.subscribe((val) => emitted.push(val));
    fixture.detectChanges();

    const dialog = openConfirmDialog(fixture);
    dialog.dispatchEvent(new Event('cancel', { cancelable: true }));
    fixture.detectChanges();

    expect(dialog.open).toBeFalse();
    expect(emitted).toEqual([null]);
  });

  it('closes only itself when another dialog opens while keys are being loaded', async () => {
    const fixture = TestBed.createComponent(ConfirmSendComponent);
    const component = fixture.componentInstance;
    fixture.detectChanges();

    ModalComponent.currentModel.next({ name: 'confirm-send', data: null });
    component.activeAccount = { address: 'tz1Source', pkh: 'tz1Source' } as any;
    component.transactions = [{ destination: 'tz1Dest', amount: 1, fee: '0.001', gasLimit: '1000', storageLimit: '0' } as any];
    component.password = 'secret';

    const injectPromise = component.inject();

    // Another dialog (e.g. a dApp operation or delegation) opens while getKeys() is pending.
    ModalComponent.currentModel.next({ name: 'operation', data: null });
    expect(ModalComponent.currentModel.value.name).toBe('operation');

    resolveKeys({ sk: 'edsk', pk: 'edpk', pkh: 'tz1Source' });
    await injectPromise;

    expect(component.isOpen).toBeFalse();
    expect(ModalComponent.currentModel.value.name).toBe('operation');
  });

  it('emits the Ledger opHash before wallet bookkeeping even if bookkeeping fails', async () => {
    const fixture = TestBed.createComponent(ConfirmSendComponent);
    const component = fixture.componentInstance;
    const walletService = TestBed.inject(WalletService) as any;
    const coordinatorService = TestBed.inject(CoordinatorService) as any;
    walletService.isLedgerWallet = () => true;

    const events: string[] = [];
    component.operationResponse.subscribe((val) => events.push(`emit:${val}`));
    coordinatorService.boost.and.callFake(async () => {
      events.push('boost');
      throw new Error('QuotaExceededError');
    });

    fixture.detectChanges();
    ModalComponent.currentModel.next({ name: 'confirm-send', data: null });
    component.activeAccount = { address: 'tz1Source', pkh: 'tz1Source' } as any;
    component.transactions = [{ destination: 'tz1Dest', amount: 1, fee: '0.001', gasLimit: '1000', storageLimit: '0' } as any];
    component.sendResponse = { payload: { signedOperation: '03deadbeef' } };

    await component.inject();

    const quiet = (e: PromiseRejectionEvent) => e.preventDefault();
    window.addEventListener('unhandledrejection', quiet);
    transfer$.next({ success: true, payload: { opHash: 'ooLedgerHash' } });
    await new Promise((r) => setTimeout(r, 5));
    window.removeEventListener('unhandledrejection', quiet);

    expect(events).toEqual(['emit:ooLedgerHash', 'boost']);
    expect(component.isSubmitting).toBeFalse();
  });
});
