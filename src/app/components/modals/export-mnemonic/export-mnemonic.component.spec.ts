import { CommonModule } from '@angular/common';
import { TestBed } from '@angular/core/testing';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { Subject } from 'rxjs';
import { ExportMnemonicComponent } from './export-mnemonic.component';
import { ModalComponent } from '../modal.component';
import { WalletDialogDirective } from '../wallet-dialog.directive';
import { WalletService } from '../../../services/wallet/wallet.service';
import { MessageService } from '../../../services/message/message.service';

describe('ExportMnemonicComponent', () => {
  let walletService: { wallet: any; revealMnemonicPhrase: jasmine.Spy; revealSocialMnemonicPhrase: jasmine.Spy };
  let messageService: { spinnerOn: boolean; startSpinner: jasmine.Spy; stopSpinner: jasmine.Spy };
  let routerEvents: Subject<any>;
  let invoker: HTMLButtonElement;

  beforeEach(async () => {
    ModalComponent.currentModel.next({ name: '', data: null });
    walletService = {
      wallet: {},
      revealMnemonicPhrase: jasmine.createSpy('revealMnemonicPhrase').and.resolveTo('alpha bravo charlie delta'),
      revealSocialMnemonicPhrase: jasmine.createSpy('revealSocialMnemonicPhrase').and.resolveTo('')
    };
    messageService = {
      spinnerOn: false,
      startSpinner: jasmine.createSpy('startSpinner'),
      stopSpinner: jasmine.createSpy('stopSpinner')
    };
    routerEvents = new Subject<any>();
    invoker = document.createElement('button');
    invoker.type = 'button';
    invoker.textContent = 'Reveal Seed Words';
    document.body.appendChild(invoker);

    await TestBed.configureTestingModule({
      imports: [CommonModule, FormsModule, WalletDialogDirective],
      declarations: [ExportMnemonicComponent],
      providers: [
        { provide: WalletService, useValue: walletService },
        { provide: MessageService, useValue: messageService },
        { provide: Router, useValue: { events: routerEvents.asObservable() } }
      ]
    }).compileComponents();
  });

  afterEach(() => {
    ModalComponent.currentModel.next({ name: '', data: null });
    invoker.remove();
  });

  it('drops seed words that finish decrypting after the dialog was closed', async () => {
    const fixture = TestBed.createComponent(ExportMnemonicComponent);
    fixture.detectChanges();
    let resolvePhrase!: (phrase: string) => void;
    walletService.revealMnemonicPhrase.and.returnValue(new Promise((resolve) => (resolvePhrase = resolve)));
    fixture.componentInstance.open();
    const pending = fixture.componentInstance.reveal();
    fixture.componentInstance.closeModal(false);
    fixture.componentInstance.open();
    resolvePhrase('alpha bravo charlie delta');
    await pending;

    expect(fixture.componentInstance.mnemonicPhrase).toBe('');
    expect(messageService.stopSpinner).toHaveBeenCalled();
  });

  it('keeps seed words out of the DOM until explicitly revealed and restores focus on Escape', async () => {
    const fixture = TestBed.createComponent(ExportMnemonicComponent);
    fixture.detectChanges();

    invoker.focus();
    ModalComponent.currentModel.next({
      name: 'export-mnemonic',
      data: { invoker, focusAfterClose: [invoker] }
    });
    fixture.detectChanges();

    const dialog = fixture.nativeElement.querySelector('dialog') as HTMLDialogElement;
    expect(dialog.open).toBeTrue();
    expect(dialog.getAttribute('aria-labelledby')).toBe('export-mnemonic-title');
    expect(dialog.getAttribute('data-dialog-entry')).toBe('invoked');

    fixture.componentInstance.pwd = 'secret';
    await fixture.componentInstance.reveal();
    fixture.detectChanges();

    expect(dialog.textContent).not.toContain('alpha bravo charlie delta');

    const revealButton = dialog.querySelector('button.seed-blur') as HTMLButtonElement;
    expect(revealButton).not.toBeNull();
    revealButton.focus();
    revealButton.click();
    fixture.detectChanges();

    expect(dialog.textContent).toContain('alpha bravo charlie delta');
    const hideButton = dialog.querySelector('button.confirm') as HTMLButtonElement;
    expect(hideButton).not.toBeNull();
    expect(document.activeElement).toBe(hideButton);
    expect(dialog.contains(document.activeElement)).toBeTrue();

    hideButton.click();
    fixture.detectChanges();
    expect(dialog.textContent).not.toContain('alpha bravo charlie delta');
    expect(document.activeElement).toBe(dialog.querySelector('button.seed-blur'));

    // Re-reveal and trigger mouseleave while Hide Seed Words holds focus: focus must stay inside the dialog on Reveal.
    (dialog.querySelector('button.seed-blur') as HTMLButtonElement).click();
    fixture.detectChanges();
    const hideButtonAgain = dialog.querySelector('button.confirm') as HTMLButtonElement;
    expect(document.activeElement).toBe(hideButtonAgain);

    const whitebox = dialog.querySelector('.whitebox') as HTMLElement;
    whitebox.dispatchEvent(new MouseEvent('mouseleave', { bubbles: false }));
    fixture.detectChanges();

    expect(dialog.textContent).not.toContain('alpha bravo charlie delta');
    expect(document.activeElement).toBe(dialog.querySelector('button.seed-blur'));
    expect(dialog.contains(document.activeElement)).toBeTrue();

    const cancel = new Event('cancel', { cancelable: true });
    dialog.dispatchEvent(cancel);
    fixture.detectChanges();

    expect(cancel.defaultPrevented).toBeTrue();
    expect(dialog.open).toBeFalse();
    expect(fixture.componentInstance.mnemonicPhrase).toBe('');
    expect(document.activeElement).toBe(invoker);
  });
});
