import { CommonModule } from '@angular/common';
import { NO_ERRORS_SCHEMA, SimpleChange } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { FormsModule } from '@angular/forms';
import { Subject } from 'rxjs';
import { SignExprComponent } from './sign-expr.component';
import { ModalComponent } from '../modal.component';
import { WalletDialogDirective } from '../wallet-dialog.directive';
import { WalletService } from '../../../services/wallet/wallet.service';
import { MessageService } from '../../../services/message/message.service';
import { TranslateService } from '@ngx-translate/core';
import { OperationService } from '../../../services/operation/operation.service';
import { LedgerService } from '../../../services/ledger/ledger.service';
import { InputValidationService } from '../../../services/input-validation/input-validation.service';
import { SubjectService } from '../../../services/subject/subject.service';

describe('SignExprComponent', () => {
  beforeEach(async () => {
    ModalComponent.currentModel.next({ name: '', data: null });
    await TestBed.configureTestingModule({
      imports: [CommonModule, FormsModule, WalletDialogDirective],
      declarations: [SignExprComponent],
      schemas: [NO_ERRORS_SCHEMA],
      providers: [
        { provide: WalletService, useValue: { isPwdWallet: () => true, isWatchWallet: () => false, isLedgerWallet: () => false } },
        { provide: MessageService, useValue: { spinnerOn: false, addSuccess: jasmine.createSpy('addSuccess'), addError: jasmine.createSpy('addError') } },
        { provide: TranslateService, useValue: {} },
        { provide: OperationService, useValue: {} },
        { provide: LedgerService, useValue: {} },
        { provide: InputValidationService, useValue: { isMessageSigning: () => true } },
        { provide: SubjectService, useValue: { beaconResponse: new Subject<boolean>() } }
      ]
    }).compileComponents();
  });

  afterEach(() => {
    ModalComponent.currentModel.next({ name: '', data: null });
  });

  it('opens an external signing dialog and emits null (rejection) when dismissed via Escape', () => {
    const fixture = TestBed.createComponent(SignExprComponent);
    const component = fixture.componentInstance;
    const emitted: any[] = [];
    component.signResponse.subscribe((val) => emitted.push(val));
    fixture.detectChanges();

    // Packed Micheline string "hi": 05 01 00000002 6869
    const request = { payload: '0501000000026869' };
    component.signRequest = request;
    component.ngOnChanges({ signRequest: new SimpleChange(undefined, request, false) });
    fixture.detectChanges();

    const dialog = fixture.nativeElement.querySelector('dialog') as HTMLDialogElement;
    expect(dialog.open).toBeTrue();
    expect(dialog.getAttribute('data-dialog-entry')).toBe('external');
    expect(dialog.getAttribute('aria-labelledby')).toBe('sign-expr-title');

    dialog.dispatchEvent(new Event('cancel', { cancelable: true }));
    fixture.detectChanges();

    expect(dialog.open).toBeFalse();
    expect(emitted).toEqual([null]);
  });

  it('ignores Escape and Close while a signature is pending so a rejection is never followed by an approval', () => {
    const fixture = TestBed.createComponent(SignExprComponent);
    const component = fixture.componentInstance;
    const emitted: any[] = [];
    component.signResponse.subscribe((val) => emitted.push(val));
    const request = { payload: '0501000000026869' };
    component.signRequest = request;
    component.ngOnChanges({ signRequest: new SimpleChange(undefined, request, false) });
    fixture.detectChanges();
    const dialog = fixture.nativeElement.querySelector('dialog') as HTMLDialogElement;

    component.messageService.spinnerOn = true;
    dialog.dispatchEvent(new Event('cancel', { cancelable: true }));
    (dialog.querySelector('button.close') as HTMLButtonElement).click();
    expect(dialog.open).toBeTrue();
    expect(emitted).toEqual([]);

    component.acceptSigning('edsig');
    expect(emitted).toEqual(['edsig']);
  });
});
