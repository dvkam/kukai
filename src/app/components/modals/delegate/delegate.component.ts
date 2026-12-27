import { ChangeDetectorRef, Component, OnInit, Input, ViewChild, ElementRef, Output, EventEmitter, OnChanges, SimpleChanges, OnDestroy } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { KeyPair, ExternalRequest } from '../../../interfaces';
import { WalletService } from '../../../services/wallet/wallet.service';
import { CoordinatorService } from '../../../services/coordinator/coordinator.service';
import { OperationService } from '../../../services/operation/operation.service';
import { ExportService } from '../../../services/export/export.service';
import { InputValidationService } from '../../../services/input-validation/input-validation.service';
import { LedgerService } from '../../../services/ledger/ledger.service';
import { LedgerWallet, Account, ImplicitAccount, OriginatedAccount, TorusWallet } from '../../../services/wallet/wallet';
import { MessageService } from '../../../services/message/message.service';
import { DelegateService } from '../../../services/delegate/delegate.service';
import { TezosDomainsService } from '../../../services/tezos-domains/tezos-domains.service';
import { ActivatedRoute, NavigationStart, Router } from '@angular/router';
import { DialogInvocation, InvokedDialog } from '../invoked-dialog';
import { ModalComponent } from '../modal.component';
import { Subscription } from 'rxjs';
import { filter } from 'rxjs/operators';
import { SubjectService } from '../../../services/subject/subject.service';
import { shouldHandleOperations } from '../../../libraries/beacon-type-check';
import { EstimateService } from '../../../services/estimate/estimate.service';
import Big from 'big.js';

export interface DelegateModalData {
  delegate: any;
  invocation?: DialogInvocation;
}

@Component({
  selector: 'app-delegate',
  templateUrl: './delegate.component.html',
  styleUrls: ['../../../../scss/components/modals/modal.scss', '../../../../scss/components/modals/invoked-dialog.scss']
})
export class DelegateComponent extends ModalComponent implements OnInit, OnChanges, OnDestroy {
  @ViewChild('dialog', { static: true }) private dialog: ElementRef<HTMLDialogElement>;
  @ViewChild('content', { static: true }) private content: ElementRef<HTMLElement>;
  private invokedDialog?: InvokedDialog;
  domainPendingLookup = false;
  estimationResult: any;
  @ViewChild('toPkhInput') toPkhView: ElementRef;
  @Input() beaconMode = false;
  @Input() externalRequest: ExternalRequest;
  @Output() operationResponse = new EventEmitter();
  activeAccount: Account;
  toPkh: string;
  delegate = null;
  fee: string = '';
  password: string;
  pwdValid: string;
  formInvalid = '';
  sendResponse: any;
  ledgerError = '';
  syncSub: Subscription;
  advanced = false;
  balanceXTZ = 0;
  isSubmitting = false;
  private isExternalRequest = false;
  get busy(): boolean {
    return this.isOpen || this.isSubmitting;
  }

  name = 'delegate-confirm';

  private subscriptions: Subscription = new Subscription();
  private destroyed = false;

  constructor(
    private route: ActivatedRoute,
    public walletService: WalletService,
    private operationService: OperationService,
    private coordinatorService: CoordinatorService,
    private exportService: ExportService,
    private inputValidationService: InputValidationService,
    private ledgerService: LedgerService,
    public messageService: MessageService,
    private tezosDomains: TezosDomainsService,
    private subjectService: SubjectService,
    private router: Router,
    private estimateService: EstimateService,
    public delegateService: DelegateService,
    private changeDetector: ChangeDetectorRef
  ) {
    super(changeDetector);
    this.router.events
      .pipe(
        filter((event) => event instanceof NavigationStart),
        takeUntilDestroyed()
      )
      .subscribe(() => {
        if (this.isOpen) this.closeModalAction(false, false);
      });
  }

  override ngOnInit(): void {
    this.invokedDialog = new InvokedDialog(this.dialog.nativeElement, this.content.nativeElement);
    if (this.walletService.wallet) {
      let address = this.route.snapshot.paramMap.get('address');
      if (this.walletService.addressExists(address)) {
        this.activeAccount = this.walletService.wallet.getAccount(address);
      }
      this.subscriptions.add(
        this.subjectService.activeAccount.subscribe((activeAccount) => {
          this.activeAccount = activeAccount;
        })
      );
    }
  }
  ngOnChanges(changes: SimpleChanges): void {
    if (this.beaconMode) {
      if (this.externalRequest?.operationRequest) {
        const opReq = this.externalRequest.operationRequest.operationDetails
          ? this.externalRequest.operationRequest.operationDetails
          : this.externalRequest.operationRequest;
        if (shouldHandleOperations(opReq, this.name)) {
          this.openExternalDelegate(opReq, this.externalRequest);
        }
      }
    }
  }

  private openExternalDelegate(opReq: any, request: any): void {
    if (ModalComponent.hasOwnConfirmationBusy()) {
      this.messageService.addWarning('A dApp request was rejected because another transfer was open. Try it again.');
      this.operationResponse.emit(null);
      return;
    }
    const address = opReq[0].delegate;
    const fallback = { address };
    this.showExternalDelegate(request, fallback);
    void this.delegateService.resolveDelegateByAddress(address).then((theDelegate) => {
      if (theDelegate && !this.destroyed && this.isOpen && this.externalRequest === request && this.delegate?.address === address) {
        this.delegate = theDelegate;
      }
    });
  }

  private showExternalDelegate(request: any, theDelegate: any): void {
    if (this.destroyed || this.externalRequest !== request) {
      return;
    }
    this.activeAccount = request.selectedAccount;
    ModalComponent.currentModel.next({
      name: '',
      data: null
    });
    this.clearForm();
    ModalComponent.currentModel.next({
      name: 'delegate-confirm',
      data: { delegate: theDelegate, externalReq: true }
    });
  }

  protected override isOwnConfirmationBusy(): boolean {
    return !this.isExternalRequest && this.busy;
  }

  override ngOnDestroy(): void {
    this.destroyed = true;
    this.invokedDialog?.close();
    this.syncSub?.unsubscribe();
    this.subscriptions.unsubscribe();
    super.ngOnDestroy();
  }

  override open(data: DelegateModalData | any): void {
    if (this.walletService.wallet) {
      const delegate = data?.delegate !== undefined ? data.delegate : data;
      const invocation: DialogInvocation | undefined = data?.invocation;
      this.clearForm(true);
      this.isExternalRequest = Boolean(data?.externalReq);
      this.toPkh = delegate?.address;
      this.delegate = delegate;
      this.estimate();
      this.balanceXTZ = this.activeAccount ? this.activeAccount.balanceXTZ / 1000000 : 0;
      if (this.walletService.isLedgerWallet()) {
        this.ledgerError = '?';
      }
      if (this.beaconMode && this.isExternalRequest) {
        this.syncSub = this.subjectService.beaconResponse.subscribe((response) => {
          this.emitOperationResponse(response ? 'silent' : '');
        });
      }
      this.isOpen = true;
      this.changeDetector.detectChanges();
      this.invokedDialog?.open(this.isExternalRequest ? undefined : invocation);
    }
  }

  override close(animate = false, restoreFocus = false): void {
    this.invokedDialog?.close({ animate, restoreFocus });
    this.isOpen = false;
  }

  async inject(): Promise<void> {
    if (this.isSubmitting) return;
    this.isSubmitting = true;
    const pwd = this.password;
    this.password = '';
    this.messageService.startSpinner('Signing operation...');
    let keys;
    try {
      keys = await this.walletService.getKeys(pwd, this.activeAccount.pkh);
    } catch {
      this.messageService.stopSpinner();
    }
    if (this.walletService.isLedgerWallet()) {
      this.broadCastLedgerTransaction();
      this.sendResponse = null;
    } else {
      if (keys) {
        this.pwdValid = '';
        this.messageService.startSpinner('Sending operation...');
        this.sendDelegation(keys);
      } else {
        this.isSubmitting = false;
        this.messageService.stopSpinner();
        if (this.walletService.wallet instanceof TorusWallet) {
          this.pwdValid = `Authorization failed`;
        } else {
          this.pwdValid = 'Wrong password!';
        }
      }
    }
  }
  async ledgerSign(): Promise<void> {
    if (this.messageService.spinnerOn) return;
    const keys = await this.walletService.getKeys('', this.activeAccount.pkh);
    if (keys) {
      this.messageService.startSpinner('');
      this.sendDelegation(keys);
    }
  }

  async sendDelegation(keys: KeyPair): Promise<void> {
    let fee = this.getFee();
    this.subscriptions.add(
      this.operationService
        .delegate(
          this.activeAccount.address,
          this.toPkh,
          Number(fee),
          this.estimationResult.customLimits[0].gasLimit,
          this.estimationResult.customLimits[0].storageLimit,
          keys
        )
        .subscribe(
          async (ans: any) => {
            this.sendResponse = ans;
            if (ans.success === true) {
              if (ans.payload.opHash) {
                this.emitOperationResponse(ans.payload.opHash);
                const metadata = {
                  delegate: this.toPkh,
                  opHash: ans.payload.opHash
                };
                this.coordinatorService.boost(this.activeAccount.address, metadata);
                this.closeModal();
                this.router.navigate([`/account/${this.activeAccount.address}`]);
              } else if (this.walletService.isLedgerWallet()) {
                this.requestLedgerSignature();
              }
            } else {
              console.log('Delegation error id ', ans.payload.msg);
              this.messageService.addError(ans.payload.msg, 0);
              this.emitOperationResponse('broadcast_error');
              this.closeModal();
            }
          },
          (err) => {
            this.isSubmitting = false;
            this.messageService.stopSpinner();
            console.log('Error Message ', JSON.stringify(err));
            this.ledgerError = 'Failed to create operation';
          }
        )
    );
  }
  async requestLedgerSignature(): Promise<void> {
    if (this.walletService.wallet instanceof LedgerWallet && this.activeAccount instanceof ImplicitAccount && this.activeAccount.derivationPath) {
      const op = this.sendResponse.payload.unsignedOperation;
      this.messageService.startSpinner('Waiting for Ledger signature');
      let signature;
      try {
        signature = await this.ledgerService.signOperation('03' + op, this.activeAccount.derivationPath);
      } finally {
        this.messageService.stopSpinner();
      }
      if (signature) {
        const signedOp = op + signature;
        this.sendResponse.payload.signedOperation = signedOp;
        this.ledgerError = '';
      } else {
        this.ledgerError = 'Failed to sign operation';
      }
    }
  }
  async broadCastLedgerTransaction(): Promise<void> {
    this.messageService.startSpinner('Broadcasting operation');
    this.operationService.broadcast(this.sendResponse.payload.signedOperation).subscribe(
      (ans: any) => {
        this.sendResponse = ans;
        if (ans.success && this.activeAccount.address) {
          this.emitOperationResponse(ans.payload.opHash);
          const metadata = {
            delegate: this.toPkh,
            opHash: ans.payload.opHash
          };
          this.coordinatorService.boost(this.activeAccount.address, metadata);
          this.closeModal();
          this.router.navigate([`/account/${this.activeAccount.address}`]);
        } else {
          this.messageService.addError(this.sendResponse.payload.msg, 0);
          this.emitOperationResponse('broadcast_error');
        }
        this.closeModal();
        console.log('ans: ' + JSON.stringify(ans));
      },
      (error) => {
        this.isSubmitting = false;
        this.messageService.stopSpinner();
        this.messageService.addError(error, 0);
        this.emitOperationResponse('broadcast_error');
      }
    );
  }
  async estimate() {
    await this.estimateService.preLoadData(this.activeAccount.pkh, this.activeAccount.pk);
    const op: any = [
      {
        kind: 'delegation',
        source: this.activeAccount.address
      }
    ];
    if (this.toPkh) {
      op[0].delegate = this.toPkh;
    }
    this.estimationResult = await this.estimateService
      .estimateOperations(op, this.activeAccount.address)
      .then((res) => {
        if (this.activeAccount.address.startsWith('KT')) {
          throw new Error('Delegation from KT1 accounts no longer supported');
        }
        return res;
      })
      .catch((e) => {
        console.error(e);
        this.messageService.addError(e?.message);
        return undefined;
      });
    if (!this.estimationResult) {
      this.emitOperationResponse('invalid_parameters');
      this.closeModal();
    }
  }
  getFee(): string {
    return this.fee !== '' ? this.fee : this.estimationResult?.fee?.toString();
  }
  clearForm(init: boolean = false): void {
    if (!init && this.syncSub) {
      this.syncSub.unsubscribe();
      this.syncSub = undefined;
    }
    this.toPkh = '';
    this.fee = '';
    this.estimationResult = undefined;
    this.password = '';
    this.pwdValid = '';
    this.formInvalid = '';
    this.sendResponse = '';
    this.ledgerError = '';
    this.domainPendingLookup = false;
    this.delegate = null;
    this.advanced = false;
    this.isSubmitting = false;
    if (!init) {
      this.isExternalRequest = false;
    }
  }
  async invalidInput(): Promise<string> {
    // if it is a tezos-domain
    if (this.toPkh && this.toPkh.indexOf('.') > -1) {
      try {
        this.domainPendingLookup = true;
        const { pkh } = await this.tezosDomains.getAddressFromDomain(this.toPkh);
        if (pkh) {
          this.toPkh = pkh;
        } else {
          this.domainPendingLookup = false;
          return 'Could not find the domain';
        }
      } catch (error) {
        return error.message;
      } finally {
        this.domainPendingLookup = false;
      }
    }
    if (
      (!this.inputValidationService.address(this.toPkh) && this.toPkh !== '') ||
      (this.toPkh.length > 1 && this.toPkh.slice(0, 2) !== 'tz') ||
      this.walletService.wallet.getImplicitAccount(this.toPkh)
    ) {
      return 'invalid delegate address';
    } else if (!this.inputValidationService.fee(this.fee)) {
      return 'invalid fee';
    } else {
      return '';
    }
  }
  // Only Numbers with Decimals
  keyPressNumbersDecimal(event, input): boolean {
    const charCode = event.which ? event.which : event.keyCode;
    if (charCode !== 46 && charCode > 31 && (charCode < 48 || charCode > 57)) {
      event.preventDefault();
      return false;
    } else if (charCode === 46 && this[input].length === 0) {
      this[input] = '0' + this[input];
    }
    return true;
  }
  download(): void {
    this.exportService.downloadOperationData(this.sendResponse.payload.unsignedOperation, false);
  }

  private emitOperationResponse(value: any): void {
    if (!this.beaconMode || this.isExternalRequest) {
      this.operationResponse.emit(value);
    }
  }

  closeModalAction(animate = true, restoreFocus = true): void {
    if (!this.isOpen || this.isSubmitting || this.messageService.spinnerOn) return;
    this.emitOperationResponse(null);
    this.closeModal(animate, restoreFocus);
  }

  closeModal(animate = false, restoreFocus = false): void {
    this.close(animate, restoreFocus);
    if (ModalComponent.currentModel.value.name === this.name) {
      ModalComponent.currentModel.next({ name: '', data: null });
    }
    this.clearForm();
    this.ledgerError = '';
    this.messageService.stopSpinner();
  }

  round(val): string {
    return Math.round(Number(val)).toString();
  }

  toPercent(val): string {
    return parseFloat((Number(val) * 100).toFixed(2)).toString() + '%';
  }
}
