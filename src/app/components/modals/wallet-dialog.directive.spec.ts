import { Component, ElementRef, ViewChild } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { WalletDialogDirective } from './wallet-dialog.directive';

@Component({
  standalone: true,
  imports: [WalletDialogDirective],
  template: `<dialog #dialog walletDialog="invoked" dialogLabelledBy="sample-dialog-title" (dialogDismiss)="dismissed = true">
    <h1 #heading id="sample-dialog-title" tabindex="-1">Sample Dialog</h1>
    <button #first type="button">Close</button>
    <input #middle type="text" aria-label="Sample input" />
    <button #last type="button">Confirm</button>
    <p #footer tabindex="-1">Dialog footer</p>
  </dialog>`
})
export class WalletDialogPositiveExampleComponent {
  @ViewChild('dialog', { static: true }) dialog!: ElementRef<HTMLDialogElement>;
  @ViewChild('heading', { static: true }) heading!: ElementRef<HTMLHeadingElement>;
  @ViewChild('first', { static: true }) first!: ElementRef<HTMLButtonElement>;
  @ViewChild('last', { static: true }) last!: ElementRef<HTMLButtonElement>;
  @ViewChild('footer', { static: true }) footer!: ElementRef<HTMLParagraphElement>;
  dismissed = false;
}

describe('WalletDialogDirective', () => {
  it('binds aria-labelledby, traps Tab/Shift+Tab across controls and non-tabbable elements, and routes cancel to dialogDismiss', () => {
    const fixture = TestBed.createComponent(WalletDialogPositiveExampleComponent);
    fixture.detectChanges();
    const { dialog, heading, first, last, footer } = fixture.componentInstance;
    const dialogEl = dialog.nativeElement;
    dialogEl.showModal();

    expect(dialogEl.getAttribute('aria-labelledby')).toBe('sample-dialog-title');
    expect(dialogEl.getAttribute('data-dialog-entry')).toBe('invoked');

    heading.nativeElement.focus();
    const shiftTabFromHeading = new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true, cancelable: true });
    heading.nativeElement.dispatchEvent(shiftTabFromHeading);
    expect(shiftTabFromHeading.defaultPrevented).toBeTrue();
    expect(document.activeElement).toBe(last.nativeElement);

    footer.nativeElement.focus();
    const tabFromFooter = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true });
    footer.nativeElement.dispatchEvent(tabFromFooter);
    expect(tabFromFooter.defaultPrevented).toBeTrue();
    expect(document.activeElement).toBe(first.nativeElement);

    first.nativeElement.focus();
    const shiftTab = new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true, cancelable: true });
    first.nativeElement.dispatchEvent(shiftTab);
    expect(shiftTab.defaultPrevented).toBeTrue();
    expect(document.activeElement).toBe(last.nativeElement);

    const tab = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true });
    last.nativeElement.dispatchEvent(tab);
    expect(tab.defaultPrevented).toBeTrue();
    expect(document.activeElement).toBe(first.nativeElement);

    const cancel = new Event('cancel', { cancelable: true });
    dialogEl.dispatchEvent(cancel);
    expect(cancel.defaultPrevented).toBeTrue();
    expect(fixture.componentInstance.dismissed).toBeTrue();
    dialogEl.inert = true;
    dialogEl.close();
  });

  it('reopens a dialog the browser closed natively, and leaves an owner-closed (inert) dialog closed', async () => {
    const fixture = TestBed.createComponent(WalletDialogPositiveExampleComponent);
    fixture.detectChanges();
    const dialogEl = fixture.componentInstance.dialog.nativeElement;
    const closed = () => new Promise((resolve) => dialogEl.addEventListener('close', resolve, { once: true }));
    dialogEl.showModal();

    let done = closed();
    dialogEl.close();
    await done;
    expect(dialogEl.open).toBeTrue();

    done = closed();
    dialogEl.close();
    dialogEl.inert = true;
    await done;
    expect(dialogEl.open).toBeFalse();
  });
});
