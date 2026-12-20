import { Directive, EventEmitter, HostListener, Input, Output } from '@angular/core';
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

  @HostListener('cancel', ['$event'])
  onCancel(event: Event): void {
    event.preventDefault();
    this.dialogDismiss.emit();
  }

  @HostListener('keydown.tab', ['$event'])
  @HostListener('keydown.shift.tab', ['$event'])
  onTab(event: KeyboardEvent): void {
    wrapDialogFocus(event);
  }
}
