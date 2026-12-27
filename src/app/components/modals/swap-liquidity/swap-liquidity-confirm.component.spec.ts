import { Subject, Subscription } from 'rxjs';
import { SwapLiquidityConfirmComponent } from './swap-liquidity-confirm.component';
import { ModalComponent } from '../modal.component';

describe('SwapLiquidityConfirmComponent', () => {
  let component: any;
  let giveKeys: (keys: any) => void;
  let send: jasmine.Spy;
  beforeEach(() => {
    ModalComponent.currentModel.next({ name: '', data: null });
    send = jasmine.createSpy('sendTransaction').and.resolveTo();
    component = Object.assign(Object.create(SwapLiquidityConfirmComponent.prototype), {
      name: 'swap-liquidity-confirm',
      isOpen: true,
      isSubmitting: false,
      transactions: [],
      activeAccount: { address: 'tz1', pkh: 'tz1' },
      subscriptions: new Subscription(),
      operationResponse: { emit: jasmine.createSpy('emit') },
      walletService: {
        wallet: {},
        isLedgerWallet: () => false,
        addressExists: () => false,
        getKeys: () => new Promise((resolve) => (giveKeys = resolve))
      },
      inputValidationService: { fee: () => true },
      messageService: { startSpinner: () => {}, stopSpinner: () => {}, addError: () => {} },
      translate: { instant: (key: string) => key },
      getTotalFee: () => '0',
      sendTransaction: send
    });
  });

  afterEach(() => {
    ModalComponent.currentModel.next({ name: '', data: null });
  });

  it('cannot be closed or sent twice while it is being sent', async () => {
    const sending = component.inject();
    component.closeModalAction();
    expect(component.operationResponse.emit).not.toHaveBeenCalled();
    await component.inject();
    giveKeys({});
    await sending;
    expect(send).toHaveBeenCalledTimes(1);
    component.isOpen = false;
    expect(component.busy).withContext('until the network has answered').toBeTrue();
    component.reset();
    expect(component.busy).toBeFalse();
  });
  it('can be closed after a wrong password', async () => {
    const sending = component.inject();
    giveKeys(undefined);
    await sending;
    component.closeModalAction();
    expect(component.operationResponse.emit).toHaveBeenCalledOnceWith(null);
  });

  it('closes only itself when another dialog opens while keys are being loaded', async () => {
    ModalComponent.currentModel.next({ name: 'swap-liquidity-confirm', data: null });
    const sending = component.inject();
    ModalComponent.currentModel.next({ name: 'delegate-confirm', data: null });
    giveKeys({});
    await sending;
    expect(component.isOpen).toBeFalse();
    expect(ModalComponent.currentModel.value.name).toBe('delegate-confirm');
  });

  it('emits the Ledger opHash before wallet bookkeeping even if bookkeeping fails', async () => {
    const broadcast$ = new Subject<any>();
    const events: string[] = [];
    component.walletService.isLedgerWallet = () => true;
    component.operationService = { broadcast: () => broadcast$.asObservable() };
    component.operationResponse = { emit: (val: any) => events.push(`emit:${val}`) };
    component.coordinatorService = {
      boost: async () => {
        events.push('boost');
        throw new Error('QuotaExceededError');
      }
    };
    component.transactions = [{ destination: 'KT1Swap', amount: '1' }];
    component.sendResponse = { payload: { signedOperation: '03deadbeef' } };

    await component.inject();

    const quiet = (e: PromiseRejectionEvent) => e.preventDefault();
    window.addEventListener('unhandledrejection', quiet);
    broadcast$.next({ success: true, payload: { opHash: 'ooSwapLedgerHash' } });
    await new Promise((r) => setTimeout(r, 5));
    window.removeEventListener('unhandledrejection', quiet);

    expect(events).toEqual(['emit:ooSwapLedgerHash', 'boost']);
    expect(component.isSubmitting).toBeFalse();
  });
});
