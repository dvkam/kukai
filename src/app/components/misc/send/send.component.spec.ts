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
    const message = { spinnerOn: false, startSpinner: async () => {}, stopSpinner: async () => {}, addError: jasmine.createSpy('addError') };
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
    ['sent', (c: ConfirmSendComponent) => c.operationResponse.emit('ooOwnTransfer')],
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
});
