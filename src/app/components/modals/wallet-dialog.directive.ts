import { Directive, ElementRef, EventEmitter, HostListener, Input, Output } from '@angular/core';
import { wrapDialogFocus } from './modal-focus';

export type WalletDialogEntry = 'invoked' | 'external';

@Directive({
  selector: 'dialog[walletDialog]',
  standalone: true,
  host: {
    '[attr.aria-labelledby]': 'dialogLabelledBy',
    '[attr.data-dialog-entry]': 'walletDialog'
  }
})
export class WalletDialogDirective {
  @Input({ required: true }) walletDialog!: WalletDialogEntry;
  @Input({ required: true }) dialogLabelledBy!: string;
  @Output() dialogDismiss = new EventEmitter<void>();

  constructor(private readonly host: ElementRef<HTMLDialogElement>) {}

  @HostListener('cancel', ['$event'])
  onCancel(event: Event): void {
    event.preventDefault();
    this.dialogDismiss.emit();
  }

  // Chrome closes a dialog natively on a repeated Escape even when `cancel` was prevented. InvokedDialog.close()
  // marks the dialog inert, so an open-but-not-inert dialog that lost the top layer was not closed by its owner.
  @HostListener('close', ['$event.target'])
  onClose(dialog: HTMLDialogElement): void {
    if (dialog === this.host.nativeElement && dialog.isConnected && !dialog.open && !dialog.inert) dialog.showModal();
  }

  @HostListener('keydown.tab', ['$event'])
  @HostListener('keydown.shift.tab', ['$event'])
  onTab(event: KeyboardEvent): void {
    wrapDialogFocus(event);
  }
}
