import { Component } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { WalletDialogDirective } from './wallet-dialog.directive';

@Component({
  standalone: true,
  imports: [WalletDialogDirective],
  template: `<dialog #dialog walletDialog="invoked" dialogLabelledBy="sample-dialog-title" (dialogDismiss)="dismissed = true">
    <h1 id="sample-dialog-title">Sample dialog</h1>
    <button #close type="button">Close</button>
    <input #field type="text" aria-label="Amount" />
    <button #confirm type="button">Confirm</button>
  </dialog>`
})
class WalletDialogExampleComponent {
  dismissed = false;
}

describe('WalletDialogDirective', () => {
  let fixture: ComponentFixture<WalletDialogExampleComponent>;
  let dialog: HTMLDialogElement;

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [WalletDialogExampleComponent] });
    fixture = TestBed.createComponent(WalletDialogExampleComponent);
    fixture.detectChanges();
    dialog = fixture.nativeElement.querySelector('dialog');
    dialog.showModal();
  });

  afterEach(() => {
    if (dialog.open) dialog.close();
  });

  it('binds aria-labelledby, traps Tab/Shift+Tab across controls, and routes cancel to dialogDismiss', () => {
    expect(dialog.getAttribute('aria-labelledby')).toBe('sample-dialog-title');
    expect(dialog.getAttribute('data-dialog-entry')).toBe('invoked');

    const [close, confirm] = Array.from(dialog.querySelectorAll<HTMLButtonElement>('button'));
    close.focus();
    const shiftTab = new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, cancelable: true, bubbles: true });
    close.dispatchEvent(shiftTab);
    expect(shiftTab.defaultPrevented).toBeTrue();
    expect(document.activeElement).toBe(confirm);

    const forwardTab = new KeyboardEvent('keydown', { key: 'Tab', cancelable: true, bubbles: true });
    confirm.dispatchEvent(forwardTab);
    expect(forwardTab.defaultPrevented).toBeTrue();
    expect(document.activeElement).toBe(close);

    const cancelEvent = new Event('cancel', { cancelable: true });
    dialog.dispatchEvent(cancelEvent);
    expect(cancelEvent.defaultPrevented).toBeTrue();
    expect(fixture.componentInstance.dismissed).toBeTrue();
  });
});
