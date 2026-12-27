import { CommonModule } from '@angular/common';
import { NO_ERRORS_SCHEMA } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { BehaviorSubject, Subject } from 'rxjs';
import { DelegateComponent } from './delegate.component';
import { ModalComponent } from '../modal.component';
import { WalletDialogDirective } from '../wallet-dialog.directive';
import { WalletService } from '../../../services/wallet/wallet.service';
import { OperationService } from '../../../services/operation/operation.service';
import { CoordinatorService } from '../../../services/coordinator/coordinator.service';
import { ExportService } from '../../../services/export/export.service';
import { InputValidationService } from '../../../services/input-validation/input-validation.service';
import { LedgerService } from '../../../services/ledger/ledger.service';
import { MessageService } from '../../../services/message/message.service';
import { TezosDomainsService } from '../../../services/tezos-domains/tezos-domains.service';
import { SubjectService } from '../../../services/subject/subject.service';
import { EstimateService } from '../../../services/estimate/estimate.service';
import { DelegateService } from '../../../services/delegate/delegate.service';

describe('DelegateComponent', () => {
  let invoker: HTMLButtonElement;
  let fallback: HTMLButtonElement;

  beforeEach(async () => {
    ModalComponent.currentModel.next({ name: '', data: null });
    invoker = document.createElement('button');
    invoker.type = 'button';
    invoker.textContent = 'DELEGATE';
    fallback = document.createElement('button');
    fallback.type = 'button';
    fallback.textContent = 'BACK';
    document.body.appendChild(fallback);
    document.body.appendChild(invoker);

    await TestBed.configureTestingModule({
      imports: [CommonModule, FormsModule, WalletDialogDirective],
      declarations: [DelegateComponent],
      schemas: [NO_ERRORS_SCHEMA],
      providers: [
        { provide: ActivatedRoute, useValue: { snapshot: { paramMap: { get: () => null } } } },
        {
          provide: WalletService,
          useValue: {
            wallet: { getAccount: () => null },
            addressExists: () => false,
            isPwdWallet: () => true,
            isLedgerWallet: () => false,
            isWatchWallet: () => false
          }
        },
        { provide: OperationService, useValue: {} },
        { provide: CoordinatorService, useValue: {} },
        { provide: ExportService, useValue: {} },
        { provide: InputValidationService, useValue: {} },
        { provide: LedgerService, useValue: {} },
        {
          provide: MessageService,
          useValue: { spinnerOn: false, stopSpinner: jasmine.createSpy('stopSpinner'), addWarning: jasmine.createSpy('addWarning') }
        },
        { provide: TezosDomainsService, useValue: {} },
        {
          provide: SubjectService,
          useValue: {
            activeAccount: new BehaviorSubject({ address: 'tz1Source', pkh: 'tz1Source', pk: 'edpk', balanceXTZ: 1000000 }),
            beaconResponse: new Subject<boolean>()
          }
        },
        { provide: Router, useValue: { events: new Subject<any>().asObservable() } },
        { provide: EstimateService, useValue: { preLoadData: () => Promise.resolve(), estimateOperations: () => Promise.resolve({ fee: 0.001 }) } },
        {
          provide: DelegateService,
          useValue: { delegates: new BehaviorSubject([]), getLogoURL: () => '', resolveDelegateByAddress: () => Promise.resolve(null) }
        }
      ]
    }).compileComponents();
  });

  afterEach(() => {
    ModalComponent.currentModel.next({ name: '', data: null });
    invoker.remove();
    fallback.remove();
  });

  it('restores focus to the fallback successor when the delegate button is removed before dismissal', () => {
    const fixture = TestBed.createComponent(DelegateComponent);
    fixture.detectChanges();

    invoker.focus();
    ModalComponent.currentModel.next({
      name: 'delegate-confirm',
      data: {
        delegate: { address: 'tz1Baker', name: 'Baker' },
        invocation: { invoker, focusAfterClose: [invoker, fallback] }
      }
    });
    fixture.detectChanges();

    invoker.remove();

    const dialog = fixture.nativeElement.querySelector('dialog') as HTMLDialogElement;
    dialog.dispatchEvent(new Event('cancel', { cancelable: true }));
    fixture.detectChanges();

    expect(dialog.open).toBeFalse();
    expect(document.activeElement).toBe(fallback);
  });

  it('emits null rejection on Escape when idle, and blocks dismissal while signing is in flight', () => {
    const fixture = TestBed.createComponent(DelegateComponent);
    const component = fixture.componentInstance;
    const emitted: any[] = [];
    component.operationResponse.subscribe((val) => emitted.push(val));
    fixture.detectChanges();

    ModalComponent.currentModel.next({
      name: 'delegate-confirm',
      data: {
        delegate: { address: 'tz1Baker', name: 'Baker' },
        invocation: { invoker, focusAfterClose: [invoker, fallback] }
      }
    });
    fixture.detectChanges();

    const dialog = fixture.nativeElement.querySelector('dialog') as HTMLDialogElement;
    component.messageService.spinnerOn = true;
    dialog.dispatchEvent(new Event('cancel', { cancelable: true }));
    fixture.detectChanges();
    expect(dialog.open).toBeTrue();
    expect(emitted).toEqual([]);

    component.messageService.spinnerOn = false;
    dialog.dispatchEvent(new Event('cancel', { cancelable: true }));
    fixture.detectChanges();
    expect(dialog.open).toBeFalse();
    expect(emitted).toEqual([null]);
  });

  it('never shows a baker other than the one the dApp request signs', async () => {
    const fixture = TestBed.createComponent(DelegateComponent);
    const component = fixture.componentInstance;
    const replies: Record<string, (baker: any) => void> = {};
    (component.delegateService as any).resolveDelegateByAddress = (address: string) => new Promise((resolve) => (replies[address] = resolve));
    component.beaconMode = true;
    fixture.detectChanges();
    const request = (delegate: string) => {
      component.externalRequest = {
        operationRequest: { operationDetails: [{ kind: 'delegation', delegate }] },
        selectedAccount: { address: 'tz1Source', pkh: 'tz1Source', pk: 'edpk', balanceXTZ: 1000000 }
      } as any;
      component.ngOnChanges({});
    };

    request('tz1First');
    expect(component.delegate).toEqual({ address: 'tz1First' });
    component.closeModalAction(false, false);
    request('tz1Second');
    replies['tz1First']({ address: 'tz1First', name: 'First' });
    await Promise.resolve();
    expect(component.delegate).toEqual({ address: 'tz1Second' });
    replies['tz1Second']({ address: 'tz1Second', name: 'Second' });
    await Promise.resolve();

    expect(component.delegate.name).toBe('Second');
    expect(component.toPkh).toBe('tz1Second');
  });

  it('rejects a dApp delegation while the user has an own delegation open and keeps the own delegation intact', () => {
    const fixture = TestBed.createComponent(DelegateComponent);
    const component = fixture.componentInstance;
    const emitted: any[] = [];
    component.operationResponse.subscribe((val) => emitted.push(val));
    component.beaconMode = true;
    fixture.detectChanges();

    // User opens their own delegation from DelegatePageComponent (no externalReq flag).
    ModalComponent.currentModel.next({
      name: 'delegate-confirm',
      data: { delegate: { address: 'tz1OwnBaker', name: 'Own Baker' } }
    });
    fixture.detectChanges();
    expect(component.isOpen).toBeTrue();
    expect(component.toPkh).toBe('tz1OwnBaker');

    // Incoming dApp delegation must be rejected without touching the user's open dialog.
    component.externalRequest = {
      operationRequest: { operationDetails: [{ kind: 'delegation', delegate: 'tz1DappBaker' }] },
      selectedAccount: { address: 'tz1Other', pkh: 'tz1Other', pk: 'edpkOther', balanceXTZ: 1000000 }
    } as any;
    component.ngOnChanges({});

    expect(emitted).toEqual([null]);
    expect(component.messageService.addWarning).toHaveBeenCalled();
    expect(component.isOpen).toBeTrue();
    expect(component.toPkh).toBe('tz1OwnBaker');
    expect(component.activeAccount.address).toBe('tz1Source');

    // Closing the user's own delegation in beaconMode must not emit a dApp response.
    component.closeModalAction(false, false);
    expect(emitted).toEqual([null]);

    // After closing, a new dApp delegation opens normally.
    component.externalRequest = {
      operationRequest: { operationDetails: [{ kind: 'delegation', delegate: 'tz1DappBaker' }] },
      selectedAccount: { address: 'tz1Other', pkh: 'tz1Other', pk: 'edpkOther', balanceXTZ: 1000000 }
    } as any;
    component.ngOnChanges({});
    expect(component.isOpen).toBeTrue();
    expect(component.toPkh).toBe('tz1DappBaker');
  });

  it('rejects a dApp delegation while another own confirmation is busy without closing it', () => {
    const fixture = TestBed.createComponent(DelegateComponent);
    const component = fixture.componentInstance;
    const emitted: any[] = [];
    component.operationResponse.subscribe((val) => emitted.push(val));
    component.beaconMode = true;
    fixture.detectChanges();

    ModalComponent.currentModel.next({ name: 'confirm-send', data: null });
    spyOn(ModalComponent, 'hasOwnConfirmationBusy').and.returnValue(true);

    component.externalRequest = {
      operationRequest: { operationDetails: [{ kind: 'delegation', delegate: 'tz1DappBaker' }] },
      selectedAccount: { address: 'tz1Other', pkh: 'tz1Other', pk: 'edpkOther', balanceXTZ: 1000000 }
    } as any;
    component.ngOnChanges({});

    expect(emitted).toEqual([null]);
    expect(component.messageService.addWarning).toHaveBeenCalled();
    expect(component.isOpen).toBeFalse();
    expect(ModalComponent.currentModel.value.name).toBe('confirm-send');
  });
});
