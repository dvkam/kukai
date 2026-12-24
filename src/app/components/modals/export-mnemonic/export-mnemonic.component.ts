import { ChangeDetectorRef, Component, ElementRef, OnDestroy, OnInit, ViewChild } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { NavigationStart, Router } from '@angular/router';
import { filter } from 'rxjs/operators';
import { MessageService } from '../../../services/message/message.service';
import { WalletService } from '../../../services/wallet/wallet.service';
import { DialogInvocation, InvokedDialog } from '../invoked-dialog';
import { ModalComponent } from '../modal.component';
import { TorusWallet } from '../../../services/wallet/wallet';

@Component({
  selector: 'app-export-mnemonic',
  templateUrl: './export-mnemonic.component.html',
  styleUrls: ['../../../../scss/components/modals/modal.scss', '../../../../scss/components/modals/invoked-dialog.scss']
})
export class ExportMnemonicComponent extends ModalComponent implements OnInit, OnDestroy {
  @ViewChild('dialog', { static: true }) private dialog: ElementRef<HTMLDialogElement>;
  @ViewChild('content', { static: true }) private content: ElementRef<HTMLElement>;
  @ViewChild('revealSeedButton') private revealSeedButton?: ElementRef<HTMLButtonElement>;
  @ViewChild('hideSeedButton') private hideSeedButton?: ElementRef<HTMLButtonElement>;
  private invokedDialog?: InvokedDialog;
  name = 'export-mnemonic';
  mnemonicPhrase = '';
  ledgerError = '';
  pwdInvalid = '';
  pwd = '';
  hideBlur = false;
  isSelectedMnemonic = false;
  isSocialWallet = false;
  private session = 0;
  constructor(public walletService: WalletService, public messageService: MessageService, private router: Router, private changeDetector: ChangeDetectorRef) {
    super(changeDetector);
    if (this.walletService.wallet) {
      if (this.walletService.wallet instanceof TorusWallet) {
        this.isSocialWallet = true;
      }
    }
    this.router.events
      .pipe(
        filter((event) => event instanceof NavigationStart),
        takeUntilDestroyed()
      )
      .subscribe(() => {
        if (this.isOpen) this.closeModal(false, false);
      });
  }

  override ngOnInit(): void {
    this.invokedDialog = new InvokedDialog(this.dialog.nativeElement, this.content.nativeElement);
  }

  override ngOnDestroy(): void {
    this.closeModal(false, false);
    super.ngOnDestroy();
  }

  override open(invocation?: DialogInvocation): void {
    this.reset();
    this.isSocialWallet = this.walletService.wallet instanceof TorusWallet;
    this.isOpen = true;
    this.changeDetector.detectChanges();
    this.invokedDialog?.open(invocation);
  }

  override close(animate = false, restoreFocus = false): void {
    this.invokedDialog?.close({ animate, restoreFocus });
    this.isOpen = false;
    this.reset();
  }

  closeModal(animate = true, restoreFocus = true): void {
    if (!this.isOpen && animate) return;
    this.close(animate, restoreFocus);
    if (ModalComponent.currentModel.value.name === this.name) {
      ModalComponent.currentModel.next({ name: '', data: null });
    }
  }

  async reveal(): Promise<void> {
    const session = this.session;
    try {
      this.messageService.startSpinner();
      const phrase = await this.walletService.revealMnemonicPhrase(this.pwd);
      this.messageService.stopSpinner();
      if (session !== this.session) return;
      this.mnemonicPhrase = phrase;
      this.pwdInvalid = this.mnemonicPhrase === '' ? 'INVALID PASSWORD' : '';
    } catch {
      this.messageService.stopSpinner();
      if (session !== this.session) return;
      this.pwdInvalid = this.mnemonicPhrase === '' ? 'INVALID PASSWORD' : '';
    }
  }

  async revealSocial(): Promise<void> {
    const session = this.session;
    try {
      this.pwdInvalid = '';
      this.messageService.startSpinner();
      const phrase = await this.walletService.revealSocialMnemonicPhrase();
      this.messageService.stopSpinner();
      if (session !== this.session) return;
      this.mnemonicPhrase = phrase;
      if (!this.mnemonicPhrase) {
        this.pwdInvalid = 'Authentication failed!';
      }
    } catch (e) {
      this.messageService.stopSpinner();
      console.error(e);
      throw new Error('Failed to reveal social mnemonic');
    }
  }

  revealSeedWords(e: Event): void {
    e.stopPropagation();
    this.hideBlur = true;
    this.changeDetector.detectChanges();
    this.hideSeedButton?.nativeElement.focus({ preventScroll: true });
  }

  hideSeedWords(e?: Event): void {
    e?.stopPropagation();
    this.hideBlur = false;
    window.getSelection()?.removeAllRanges();
    this.changeDetector.detectChanges();
    this.revealSeedButton?.nativeElement.focus({ preventScroll: true });
  }

  mouseOut(e: Event): void {
    e.stopPropagation();
    const shouldMoveFocus = this.hideBlur && document.activeElement === this.hideSeedButton?.nativeElement;
    this.hideBlur = false;
    window.getSelection()?.removeAllRanges();
    if (shouldMoveFocus) {
      this.changeDetector.detectChanges();
      this.revealSeedButton?.nativeElement.focus({ preventScroll: true });
    }
  }
  checkSelection(ev: Event): void {
    ev.stopPropagation();
    if (this.isTextSelected()) {
      this.isSelectedMnemonic = true;
    }
  }
  private isTextSelected(): boolean {
    let selection: Selection;
    if (window.getSelection) {
      selection = window.getSelection();
    } else if (document.getSelection) {
      selection = document.getSelection();
    } else return false;
    return !selection?.isCollapsed;
  }
  reset(): void {
    this.session++; // a decryption that is still running must not write into a later dialog
    this.mnemonicPhrase = '';
    this.ledgerError = '';
    this.pwdInvalid = '';
    this.pwd = '';
    this.hideBlur = false;
    this.isSelectedMnemonic = false;
  }
}
