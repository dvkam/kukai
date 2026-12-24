import { CommonModule } from '@angular/common';
import { TestBed } from '@angular/core/testing';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { Subject } from 'rxjs';
import { NewImplicitComponent } from './new-implicit.component';
import { ModalComponent } from '../modal.component';
import { WalletDialogDirective } from '../wallet-dialog.directive';
import { WalletService } from '../../../services/wallet/wallet.service';
import { CoordinatorService } from '../../../services/coordinator/coordinator.service';
import { MessageService } from '../../../services/message/message.service';
import { LedgerService } from '../../../services/ledger/ledger.service';

describe('NewImplicitComponent', () => {
  let invoker: HTMLButtonElement;

  beforeEach(async () => {
    ModalComponent.currentModel.next({ name: '', data: null });
    invoker = document.createElement('button');
    invoker.type = 'button';
    invoker.textContent = 'Add account';
    document.body.appendChild(invoker);

    await TestBed.configureTestingModule({
      imports: [CommonModule, FormsModule, WalletDialogDirective],
      declarations: [NewImplicitComponent],
      providers: [
        { provide: WalletService, useValue: { isHdWallet: () => true, wallet: null } },
        { provide: CoordinatorService, useValue: { start: jasmine.createSpy('start'), defaultDelayActivity: 0 } },
        {
          provide: MessageService,
          useValue: { spinnerOn: false, startSpinner: jasmine.createSpy('startSpinner'), stopSpinner: jasmine.createSpy('stopSpinner') }
        },
        { provide: Router, useValue: { events: new Subject<any>().asObservable(), navigateByUrl: jasmine.createSpy('navigateByUrl') } },
        { provide: LedgerService, useValue: { getPublicAddress: jasmine.createSpy('getPublicAddress') } }
      ]
    }).compileComponents();
  });

  afterEach(() => {
    ModalComponent.currentModel.next({ name: '', data: null });
    invoker.remove();
  });

  it('opens a named dialog, focuses the labelled password input, and restores focus to the invoker on Escape', () => {
    const fixture = TestBed.createComponent(NewImplicitComponent);
    fixture.detectChanges();

    invoker.focus();
    ModalComponent.currentModel.next({
      name: 'new-implicit',
      data: { invoker, focusAfterClose: [invoker] }
    });
    fixture.detectChanges();

    const dialog = fixture.nativeElement.querySelector('dialog') as HTMLDialogElement;
    const passwordInput = dialog.querySelector('#new-implicit-password') as HTMLInputElement;
    const label = dialog.querySelector('label[for="new-implicit-password"]') as HTMLLabelElement;

    expect(dialog.open).toBeTrue();
    expect(dialog.getAttribute('aria-labelledby')).toBe('new-implicit-title');
    expect(label).not.toBeNull();
    expect(document.activeElement).toBe(passwordInput);

    dialog.dispatchEvent(new Event('cancel', { cancelable: true }));
    fixture.detectChanges();

    expect(dialog.open).toBeFalse();
    expect(document.activeElement).toBe(invoker);
  });
});
