import { ChangeDetectorRef, Component, OnDestroy, OnInit, ViewChild, ElementRef } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { NavigationStart, Router } from '@angular/router';
import { filter } from 'rxjs/operators';
import { WalletService } from '../../../services/wallet/wallet.service';
import { HdWallet, LedgerWallet } from '../../../services/wallet/wallet';
import { CoordinatorService } from '../../../services/coordinator/coordinator.service';
import { MessageService } from '../../../services/message/message.service';
import { DialogInvocation, InvokedDialog } from '../invoked-dialog';
import { ModalComponent } from '../modal.component';
import { LedgerService } from '../../../services/ledger/ledger.service';
import { pkToPkh } from '../../../libraries/utils';

@Component({
  selector: 'app-new-implicit',
  templateUrl: './new-implicit.component.html',
  styleUrls: ['../../../../scss/components/modals/modal.scss', '../../../../scss/components/modals/invoked-dialog.scss']
})
export class NewImplicitComponent extends ModalComponent implements OnInit, OnDestroy {
  @ViewChild('dialog', { static: true }) private dialog: ElementRef<HTMLDialogElement>;
  @ViewChild('content', { static: true }) private content: ElementRef<HTMLElement>;
  @ViewChild('pwdInput') pwdView?: ElementRef<HTMLInputElement>;
  password = '';
  errorMsg = '';
  name = 'new-implicit';
  private invokedDialog?: InvokedDialog;

  constructor(
    public walletService: WalletService,
    private coordinatorService: CoordinatorService,
    public messageService: MessageService,
    private router: Router,
    private ledgerService: LedgerService,
    private changeDetector: ChangeDetectorRef
  ) {
    super(changeDetector);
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
    this.clear();
    this.isOpen = true;
    this.changeDetector.detectChanges();
    this.invokedDialog?.open(invocation);
    if (this.walletService.isHdWallet() && this.pwdView?.nativeElement) {
      this.pwdView.nativeElement.focus({ preventScroll: true });
    }
  }

  override close(animate = false, restoreFocus = false): void {
    this.invokedDialog?.close({ animate, restoreFocus });
    this.isOpen = false;
  }

  openModal(invocation?: DialogInvocation): void {
    if (this.openPkhSpot()) {
      if (this.walletService.wallet instanceof HdWallet) {
        ModalComponent.currentModel.next({ name: this.name, data: invocation ?? null });
      }
    } else {
      this.messageService.addWarning("Can't create additional accounts when an unused account already exists");
    }
  }

  closeModal(animate = true, restoreFocus = true): void {
    if (!this.isOpen && animate) return;
    this.close(animate, restoreFocus);
    if (ModalComponent.currentModel.value.name === this.name) {
      ModalComponent.currentModel.next({ name: '', data: null });
    }
    this.clear();
  }

  async addPkh(): Promise<void> {
    if (this.openPkhSpot()) {
      this.messageService.startSpinner('Creating new account');
      let pkh;
      if (this.walletService.wallet instanceof LedgerWallet) {
        const path = `44'/1729'/${this.walletService.wallet.index}'/0'`;
        try {
          const newAcc: string = await this.ledgerService.getPublicAddress(path);
          this.walletService.addImplicitAccount(newAcc, path, true);
          pkh = pkToPkh(newAcc);
        } catch (e) {
          this.messageService.stopSpinner();
          throw e;
        }
      } else {
        pkh = await this.walletService.incrementAccountIndex(this.password);
      }
      if (pkh) {
        this.coordinatorService.start(pkh, this.coordinatorService.defaultDelayActivity);
        this.closeModal(false, false);
        this.router.navigateByUrl(`/account/${pkh}`);
      } else {
        this.errorMsg = 'Wrong password!';
      }
      this.messageService.stopSpinner();
    } else {
      console.log('blocked!');
      this.messageService.addError("Can't create additional accounts when an unused account already exists");
    }
  }

  openPkhSpot(): boolean {
    if (this.walletService.wallet instanceof HdWallet || this.walletService.wallet instanceof LedgerWallet) {
      if (this.walletService.wallet instanceof LedgerWallet) {
        if (this.walletService.wallet.index === 0) {
          return true;
        } else if (!this.walletService.wallet.index) {
          return false;
        }
      }
      const balance: number = this.walletService.wallet.implicitAccounts[this.walletService.wallet.index - 1].balanceXTZ;
      const tokens = this.walletService.wallet.implicitAccounts[this.walletService.wallet.index - 1].tokens?.length;
      return (balance && balance > 0) || (tokens && tokens > 0);
    }
    return false;
  }

  clear(): void {
    this.password = '';
    this.errorMsg = '';
  }
}
