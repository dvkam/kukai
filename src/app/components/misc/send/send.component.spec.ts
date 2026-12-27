import { CommonModule } from '@angular/common';
import { NO_ERRORS_SCHEMA } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { FormsModule } from '@angular/forms';
import { RouterTestingModule } from '@angular/router/testing';
import { EstimateService } from '../../../services/estimate/estimate.service';
import { InputValidationService } from '../../../services/input-validation/input-validation.service';
import { TezosDomainsService } from '../../../services/tezos-domains/tezos-domains.service';
import { TokenBalancesService } from '../../../services/token-balances/token-balances.service';
import { TokenService } from '../../../services/token/token.service';
import { TorusService } from '../../../services/torus/torus.service';
import { WalletService } from '../../../services/wallet/wallet.service';
import { OperationService } from '../../../services/operation/operation.service';
import { ImplicitAccount } from '../../../services/wallet/wallet';
import { ModalComponent } from '../../modals/modal.component';
import { WalletDialogDirective } from '../../modals/wallet-dialog.directive';
import { PrepareSendComponent } from '../../modals/send/prepare/prepare-send.component';
import { ConfirmSendComponent } from '../../modals/send/confirm/send-confirmation.component';
import { SendComponent } from './send.component';
import { SubjectService } from '../../../services/subject/subject.service';
import { MessageService } from '../../../services/message/message.service';
import { CoordinatorService } from '../../../services/coordinator/coordinator.service';
import { LookupService } from '../../../services/lookup/lookup.service';
import { LedgerService } from '../../../services/ledger/ledger.service';
import { TzktService } from '../../../services/indexer/tzkt/tzkt.service';
import { http_imports, translate_imports, ErrorHandlingService } from '../../../../../spec/helpers/service.helper';
import { of, Subject } from 'rxjs';

const A = 'tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcjb';
const B = 'tz1aSkwEot3L2kmUvcoxzjMomb9mvBNuzFK6';
const C = 'tz1gjaF81ZRRvdzjobyfVNsAeSC6PScjfQwN';
const D = 'tz1KqTpEZ7Yob7QbPE4Hy4Wo8fHG8LhKxZSx';
const TOKEN = 'KT1PWx2mnDueood7fEmfbBDKx1D9BAnnXitn:0';

function type(el: HTMLInputElement | HTMLTextAreaElement, value: string) {
  el.value = value;
  el.dispatchEvent(new Event('input', { bubbles: true }));
}

describe('Send draft and dApp requests', () => {
  let estimate: jasmine.Spy;
  let fixture: ComponentFixture<SendComponent>;
  let subject: SubjectService;
  let account: ImplicitAccount;
  let other: ImplicitAccount;
  let storageLimit: number;

  beforeEach(async () => {
    ModalComponent.currentModel.next({ name: '', data: null });
    account = new ImplicitAccount('edpkA', A as any);
    (account as any).address = (account as any).pkh = A;
    other = new ImplicitAccount('edpkB', B as any);
    (other as any).address = (other as any).pkh = B;
    for (const a of [account, other]) {
      a.availableBalance = 100_000_000;
      spyOn(a, 'getTokenBalance').and.returnValue('50');
    }
    storageLimit = 0;
    estimate = jasmine.createSpy('estimateTransactions').and.callFake((txs, _from, _token, callback) =>
      callback({
        customLimits: txs.map(() => ({ gasLimit: 200, storageLimit })),
        fee: 0.0004,
        burn: 0,
        gas: 200 * txs.length,
        storage: storageLimit,
        reveal: false
      })
    );
    const message = {
      spinnerOn: false,
      startSpinner: async () => {},
      stopSpinner: async () => {},
      addError: jasmine.createSpy('addError'),
      addWarning: () => {}
    };
    await TestBed.configureTestingModule({
      declarations: [SendComponent, PrepareSendComponent, ConfirmSendComponent],
      imports: [CommonModule, FormsModule, RouterTestingModule, WalletDialogDirective, http_imports, translate_imports],
      schemas: [NO_ERRORS_SCHEMA],
      providers: [
        SubjectService,
        OperationService,
        ErrorHandlingService,
        InputValidationService,
        {
          provide: TokenService,
          useValue: { getAsset: (id: string) => (id ? { name: 'Token', symbol: 'TOK', decimals: 0, balance: '50' } : null), isKnownTokenContract: () => false }
        },
        { provide: TokenBalancesService, useValue: { isNFT: () => false } },
        { provide: EstimateService, useValue: { storageCostPerByte: '250', preLoadData: async () => {}, estimateTransactions: estimate } },
        { provide: WalletService, useValue: { wallet: { XTZrate: 1 }, isLedgerWallet: () => false, isPwdWallet: () => true, isWatchWallet: () => false } },
        { provide: TorusService, useValue: { verifierMapKeys: [], verifierMap: {} } },
        { provide: TezosDomainsService, useValue: { unsupportedNetwork: true, getDomainFromAddress: async () => '' } },
        { provide: MessageService, useValue: message },
        { provide: CoordinatorService, useValue: {} },
        { provide: LookupService, useValue: { resolve: () => ({ name: '' }) } },
        { provide: LedgerService, useValue: {} },
        { provide: TzktService, useValue: {} }
      ]
    }).compileComponents();
    fixture = TestBed.createComponent(SendComponent);
    subject = TestBed.inject(SubjectService);
    fixture.detectChanges();
  });
  afterEach(() => ModalComponent.currentModel.next({ name: '', data: null }));

  const q = <T extends HTMLElement>(s: string) => fixture.nativeElement.querySelector(s) as T;
  async function open(tokenTransfer: string | null) {
    subject.prepareTokenTransfer.next({ account, tokenTransfer: tokenTransfer as any, symbol: tokenTransfer ? 'TOK' : 'tez' });
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
  }

  function prepare(): PrepareSendComponent {
    return fixture.debugElement.query((d) => d.componentInstance instanceof PrepareSendComponent).componentInstance;
  }
  function confirmation(): ConfirmSendComponent {
    return fixture.debugElement.query((d) => d.componentInstance instanceof ConfirmSendComponent).componentInstance;
  }
  function preview(): void {
    q<HTMLButtonElement>('.prepare-send-dialog .confirm').click();
    fixture.detectChanges();
  }
  async function requestFromDapp(): Promise<void> {
    fixture.componentRef.setInput('externalRequest', {
      selectedAccount: other,
      operationRequest: { operationDetails: [{ kind: 'transaction', destination: D, amount: '1' }] }
    });
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
  }
  async function draftToken(): Promise<void> {
    await open(TOKEN);
    type(q('#prepare-send-amount'), '5');
    type(q('#prepare-send-recipient'), C);
    fixture.detectChanges();
  }
  function expectOwnDraft(): void {
    fixture.componentRef.setInput('externalRequest', null);
    fixture.detectChanges();
    expect(q('#prepare-send-title').textContent).toContain('Send TOK');
    preview();
    expect(confirmation().tokenTransfer).toBe(TOKEN);
    expect(confirmation().activeAccount.address).toBe(A);
    expect(q('.confirm-send .amount').textContent).toContain('5 TOK');
  }

  it('confirms a token draft with its own token and account after a dApp request failed', async () => {
    await draftToken();
    estimate.and.callFake((_txs, _from, _token, callback) => callback({ error: { message: 'contract rejected' } }));
    await requestFromDapp();
    expectOwnDraft();
  });

  it('confirms a token draft with its own token and account while a dApp request is being estimated', async () => {
    await draftToken();
    estimate.and.stub();
    await requestFromDapp();
    expectOwnDraft();
  });

  it('confirms a dApp request with its own account and token when a draft is opened meanwhile', async () => {
    let answer!: (res: any) => void;
    estimate.and.callFake((_txs, _from, _token, callback) => (answer = callback));
    await requestFromDapp();
    const [txs] = estimate.calls.mostRecent().args;
    await open(TOKEN);
    answer({ customLimits: txs.map(() => ({ gasLimit: 200, storageLimit: 0 })), fee: 0.0004, burn: 0, gas: 200, storage: 0, reveal: false });
    fixture.detectChanges();
    expect(confirmation().activeAccount.address).toBe(B);
    expect(confirmation().tokenTransfer).toBeFalsy();
    expect(confirmation().transactions[0].destination).toBe(D);
  });

  for (const [name, res, message] of [
    ['was dropped', null, 'Simulation error'],
    ['failed', { error: { message: 'contract rejected' } }, 'contract rejected']
  ] as const) {
    it(`does not reuse the estimate of the previous recipient when the new one ${name}`, async () => {
      await open(null);
      type(q('#prepare-send-amount'), '1');
      type(q('#prepare-send-recipient'), B);
      fixture.detectChanges();
      estimate.and.callFake((_txs, _from, _token, callback) => callback(res));
      type(q('#prepare-send-recipient'), C);
      fixture.detectChanges();
      preview();
      expect(prepare().formInvalid).toBe(message);
      expect(fixture.componentInstance.confirmRequest).toBeNull();

      estimate.and.callFake((_txs, _from, _token, callback) =>
        callback({ customLimits: [{ gasLimit: 200, storageLimit: 257 }], fee: 0.0004, burn: 0, gas: 200, storage: 257, reveal: false })
      );
      preview();
      expect(confirmation().transactions[0]).toEqual(jasmine.objectContaining({ destination: C, storageLimit: '257' }));
    });
  }

  it('estimates again when the amount for a contract changes', async () => {
    await open(null);
    type(q('#prepare-send-recipient'), TOKEN.split(':')[0]);
    type(q('#prepare-send-amount'), '1');
    fixture.detectChanges();
    estimate.calls.reset();
    type(q('#prepare-send-amount'), '2');
    fixture.detectChanges();
    expect(estimate).toHaveBeenCalledTimes(1);
    expect(estimate.calls.mostRecent().args[0][0].amount).toBe('2');
  });

  it('confirms a swap, which has no send draft', () => {
    subject.activeAccount.next(account);
    const swap = { kind: 'transaction', destination: fixture.componentInstance.lqdContract, amount: '1', parameters: { entrypoint: 'xtzToToken' } };
    fixture.debugElement.query((d) => d.name === 'app-swap-liquidity').triggerEventHandler('prepareResponse', [swap]);
    expect(fixture.componentInstance.confirmSwapLiquidityRequest.account).toBe(account);
    expect(fixture.componentInstance.confirmSwapLiquidityRequest.transactions).toEqual([swap] as any);
  });

  it('answers a dApp request whose estimate was replaced', async () => {
    const response = spyOn(fixture.componentInstance.operationResponse, 'emit');
    // The queue drops a waiting request for a newer one, after estimateTransactions() has returned.
    estimate.and.callFake((_txs, _from, _token, callback) => void Promise.resolve().then(() => callback(null)));
    await requestFromDapp();
    expect(response).toHaveBeenCalledOnceWith('unknown_error');
    expect(TestBed.inject(MessageService).addError).toHaveBeenCalledOnceWith('Simulation error', 0);
  });

  it('estimates again when a complete recipient is replaced by another one', async () => {
    await open(null);
    type(q('#prepare-send-amount'), '1');
    type(q('#prepare-send-recipient'), B);
    fixture.detectChanges();
    // An address without any history costs 257 bytes of storage.
    storageLimit = 257;
    type(q('#prepare-send-recipient'), C);
    fixture.detectChanges();
    preview();
    expect(estimate).toHaveBeenCalledTimes(2);
    expect(confirmation().transactions[0]).toEqual(jasmine.objectContaining({ destination: C, storageLimit: '257' }));
  });

  it('estimates again when a line is added to a batch', async () => {
    await open(null);
    prepare().toggleDestination();
    fixture.detectChanges();
    await fixture.whenStable();
    type(q('#prepare-send-batch'), `${B} 1;`);
    fixture.detectChanges();
    type(q('#prepare-send-batch'), `${B} 1;\n${C} 2;`);
    fixture.detectChanges();
    preview();
    expect(prepare().formInvalid).toBe('');
    expect(confirmation().transactions.map((tx) => tx.destination)).toEqual([B, C]);
  });

  it('accepts the newest estimate when the one for the previous recipient fails', async () => {
    const answers: ((res: any) => void)[] = [];
    estimate.and.callFake((_txs, _from, _token, callback) => void answers.push(callback));
    await open(null);
    type(q('#prepare-send-amount'), '1');
    type(q('#prepare-send-recipient'), B);
    type(q('#prepare-send-recipient'), C);
    fixture.detectChanges();
    answers[0]({ error: { message: 'contract rejected' } });
    answers[1]({ customLimits: [{ gasLimit: 200, storageLimit: 257 }], fee: 0.0004, burn: 0, gas: 200, storage: 257, reveal: false });
    preview();
    expect(confirmation().transactions[0]).toEqual(jasmine.objectContaining({ destination: C, storageLimit: '257' }));
    expect(estimate).toHaveBeenCalledTimes(2);
  });

  for (const [name, answer] of [
    ['sent', (c: ConfirmSendComponent) => (ModalComponent.currentModel.next({ name: '', data: null }), c.operationResponse.emit('ooOwnTransfer'))],
    ['cancelled', (c: ConfirmSendComponent) => c.closeModalAction()]
  ] as const) {
    it(`does not answer a waiting dApp request when the user's own transfer is ${name}`, async () => {
      const response = spyOn(fixture.componentInstance.operationResponse, 'emit');
      await draftToken();
      let estimated!: (res: any) => void;
      estimate.and.callFake((_txs, _from, _token, callback) => (estimated = callback));
      await requestFromDapp();
      preview();
      expect(confirmation().activeAccount.address).toBe(A);
      answer(confirmation());
      fixture.detectChanges();
      expect(response).not.toHaveBeenCalled();

      estimated({ customLimits: [{ gasLimit: 200, storageLimit: 0 }], fee: 0.0004, burn: 0, gas: 200, storage: 0, reveal: false });
      fixture.detectChanges();
      expect(confirmation().transactions[0].destination).toBe(D);
      confirmation().operationResponse.emit('ooDappTransfer');
      expect(response).toHaveBeenCalledOnceWith('ooDappTransfer');
    });
  }

  it('estimates a draft and a dApp request with their own accounts', async () => {
    await draftToken();
    expect(estimate.calls.mostRecent().args[4]).toBe(account);
    await requestFromDapp();
    expect(estimate.calls.mostRecent().args[4]).toBe(other);
  });

  describe('with a swap confirmation', () => {
    const lqd = 'KT1TxqZ8QtKvLu3V3JH7Gx58n7Co8pgtpQU5';
    const swapValue = { prim: 'Pair', args: [{ string: B }, { prim: 'Pair', args: [{ int: '1' }, { string: '2030-01-01T00:00:00Z' }] }] };
    const swapDialog = () => fixture.debugElement.query((d) => d.name === 'app-swap-liquidity-confirm');
    async function requestSwap() {
      fixture.componentRef.setInput('externalRequest', {
        selectedAccount: other,
        operationRequest: {
          operationDetails: [{ kind: 'transaction', destination: lqd, amount: '1', parameters: { entrypoint: 'xtzToToken', value: swapValue } }]
        }
      });
      fixture.detectChanges();
      await fixture.whenStable();
      fixture.detectChanges();
    }
    async function swapFromDapp() {
      await requestSwap();
      expect(fixture.componentInstance.confirmSwapLiquidityRequest?.externalReq).toBeTrue();
      // What the real swap confirmation does in ngOnChanges.
      ModalComponent.currentModel.next({ name: 'swap-liquidity-confirm', data: null });
    }
    it('rejects a dApp swap while the own confirmation is open', async () => {
      const response = spyOn(fixture.componentInstance.operationResponse, 'emit');
      await draftToken();
      preview();
      await requestSwap();
      expect(response).toHaveBeenCalledOnceWith(null);
      expect(fixture.componentInstance.confirmSwapLiquidityRequest).toBeNull();
      expect(confirmation().isOpen).toBeTrue();
    });
    it('answers a dApp swap after the own confirmation was closed without an answer', async () => {
      const response = spyOn(fixture.componentInstance.operationResponse, 'emit');
      await draftToken();
      preview();
      ModalComponent.currentModel.next({ name: '', data: null });
      await swapFromDapp();
      swapDialog().triggerEventHandler('operationResponse', 'ooDappSwap');
      expect(response).toHaveBeenCalledOnceWith('ooDappSwap');
    });
    it('does not answer a dApp transfer with the own swap', async () => {
      const response = spyOn(fixture.componentInstance.operationResponse, 'emit');
      subject.activeAccount.next(account);
      const swap = { kind: 'transaction', destination: lqd, amount: '1', parameters: { entrypoint: 'xtzToToken' } };
      fixture.debugElement.query((d) => d.name === 'app-swap-liquidity').triggerEventHandler('prepareResponse', [swap]);
      fixture.detectChanges();
      await requestFromDapp();
      expect(confirmation().isOpen).toBeTrue();
      swapDialog().triggerEventHandler('operationResponse', 'ooOwnSwap');
      fixture.detectChanges();
      expect(response).not.toHaveBeenCalled();
      confirmation().operationResponse.emit('ooDapp');
      expect(response).toHaveBeenCalledOnceWith('ooDapp');
    });
  });

  describe('with an own confirmation', () => {
    for (const state of ['open', 'being sent'] as const) {
      it(`keeps the own confirmation and answers the dApp while it is ${state}`, async () => {
        const response = spyOn(fixture.componentInstance.operationResponse, 'emit');
        await draftToken();
        preview();
        if (state === 'being sent') {
          confirmation().isSubmitting = true;
          ModalComponent.currentModel.next({ name: '', data: null });
        }
        await requestFromDapp();
        expect(response).toHaveBeenCalledOnceWith(null);
        expect(confirmation().isOpen).toBe(state === 'open');
        expect(confirmation().activeAccount.address).toBe(A);
        expect(confirmation().transactions[0].destination).toBe(C);
        ModalComponent.currentModel.next({ name: '', data: null }); // inject() closes the dialog before the answer
        confirmation().operationResponse.emit('ooOwn');
        confirmation().reset();
        fixture.detectChanges();
        expect(response).toHaveBeenCalledTimes(1);

        fixture.componentRef.setInput('externalRequest', null);
        await requestFromDapp();
        expect(confirmation().isOpen).toBeTrue();
        expect(confirmation().transactions[0].destination).toBe(D);
      });
    }
    it('shows the next dApp request after the own confirmation was force-closed without an answer', async () => {
      const response = spyOn(fixture.componentInstance.operationResponse, 'emit');
      await draftToken();
      preview();
      ModalComponent.currentModel.next({ name: '', data: null });
      await requestFromDapp();
      expect(confirmation().isOpen).toBeTrue();
      expect(confirmation().transactions[0].destination).toBe(D);
      confirmation().operationResponse.emit('ooDapp');
      expect(response).toHaveBeenCalledOnceWith('ooDapp');
    });

    it('rejects a dApp transfer while another own confirmation (e.g. delegation) is busy', async () => {
      const response = spyOn(fixture.componentInstance.operationResponse, 'emit');
      ModalComponent.currentModel.next({ name: 'delegate-confirm', data: null });
      spyOn(ModalComponent, 'hasOwnConfirmationBusy').and.returnValue(true);
      await requestFromDapp();
      expect(response).toHaveBeenCalledOnceWith(null);
      expect(confirmation().isOpen).toBeFalse();
      expect(ModalComponent.currentModel.value.name).toBe('delegate-confirm');
    });
  });

  describe('with an earlier request', () => {
    async function secondDappRequest() {
      fixture.componentRef.setInput('externalRequest', {
        selectedAccount: other,
        operationRequest: { operationDetails: [{ kind: 'transaction', destination: C, amount: '2' }] }
      });
      fixture.detectChanges();
      await fixture.whenStable();
      fixture.detectChanges();
    }
    const KEYS = { sk: 's', pk: 'p', pkh: B };
    it('embedded: shows a second dApp request instead of reporting the first one as aborted', async () => {
      const response = spyOn(fixture.componentInstance.operationResponse, 'emit');
      await requestFromDapp();
      expect(confirmation().isOpen).toBeTrue();
      await secondDappRequest();
      expect(response).not.toHaveBeenCalled();
      expect(confirmation().transactions[0].destination).toBe(C);
    });
    it('embedded: the hash of a transfer that is being sent still reaches the page', async () => {
      const answers: any[] = [];
      // EmbeddedComponent.operationResponse clears externalRequest, and *ngIf then destroys app-send.
      fixture.componentInstance.operationResponse.subscribe((a) => {
        answers.push(a);
        setTimeout(() => fixture.destroy());
      });
      const network = new Subject<any>();
      spyOn(TestBed.inject(OperationService), 'transfer').and.returnValue(network);
      (TestBed.inject(WalletService) as any).getKeys = async () => KEYS;
      (TestBed.inject(CoordinatorService) as any).boost = async () => {};
      (TestBed.inject(WalletService) as any).addressExists = () => false;
      await requestFromDapp();
      await confirmation().inject();
      expect(network.observers.length > 0).toBeTrue();
      fixture.componentRef.setInput('externalRequest', {
        selectedAccount: other,
        operationRequest: { operationDetails: [{ kind: 'transaction', destination: C, amount: '2' }] }
      });
      fixture.detectChanges();
      await new Promise((r) => setTimeout(r, 20));
      await new Promise((r) => setTimeout(r, 5));
      expect(network.observers.length > 0)
        .withContext('still listening')
        .toBeTrue();
      network.next({ success: true, payload: { opHash: 'ooFirst' } });
      await new Promise((r) => setTimeout(r, 5));
      expect(answers).toEqual(['ooFirst']);
    });
    it('shows the next dApp request when the bookkeeping after the own transfer failed', async () => {
      const network = new Subject<any>();
      const response = spyOn(fixture.componentInstance.operationResponse, 'emit');
      spyOn(TestBed.inject(OperationService), 'transfer').and.returnValue(network);
      (TestBed.inject(WalletService) as any).getKeys = async () => KEYS;
      (TestBed.inject(CoordinatorService) as any).boost = () => {
        throw new Error('quota exceeded');
      };
      await draftToken();
      preview();
      const c = confirmation();
      await c.inject();
      const quiet = (e: PromiseRejectionEvent) => e.preventDefault();
      window.addEventListener('unhandledrejection', quiet);
      network.next({ success: true, payload: { opHash: 'ooOwn' } });
      await new Promise((r) => setTimeout(r, 5));
      window.removeEventListener('unhandledrejection', quiet);
      fixture.detectChanges();
      expect(c.isSubmitting).withContext('reset() was never reached').toBeTrue();
      await requestFromDapp();
      expect(response).not.toHaveBeenCalled();
      expect(confirmation().isOpen).toBeTrue();
      expect(confirmation().transactions[0].destination).toBe(D);
    });
    it('Ledger: shows the next dApp request after the first one could not be prepared', async () => {
      const response = spyOn(fixture.componentInstance.operationResponse, 'emit');
      spyOn(TestBed.inject(OperationService), 'transfer').and.returnValue(of({ success: false, payload: { msg: 'node' } }));
      (TestBed.inject(WalletService) as any).getKeys = async () => KEYS;
      (TestBed.inject(WalletService) as any).isLedgerWallet = () => true;
      await requestFromDapp();
      await confirmation().ledgerRetry();
      await new Promise((r) => setTimeout(r, 5));
      expect(response).toHaveBeenCalledOnceWith('broadcast_error');
      expect(confirmation().isOpen).toBeTrue();
      fixture.componentRef.setInput('externalRequest', null);
      fixture.detectChanges();
      await secondDappRequest();
      expect(response).toHaveBeenCalledTimes(1);
      expect(confirmation().transactions[0]?.destination).toBe(C);
    });
  });
});
