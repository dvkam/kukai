import { SwapLiquidityConfirmComponent } from './swap-liquidity-confirm.component';

describe('SwapLiquidityConfirmComponent', () => {
  let component: any;
  let giveKeys: (keys: any) => void;
  let send: jasmine.Spy;
  beforeEach(() => {
    send = jasmine.createSpy('sendTransaction').and.resolveTo();
    component = Object.assign(Object.create(SwapLiquidityConfirmComponent.prototype), {
      isOpen: true,
      isSubmitting: false,
      transactions: [],
      activeAccount: { pkh: 'tz1' },
      operationResponse: { emit: jasmine.createSpy('emit') },
      walletService: { wallet: {}, isLedgerWallet: () => false, getKeys: () => new Promise((resolve) => (giveKeys = resolve)) },
      inputValidationService: { fee: () => true },
      messageService: { startSpinner: () => {}, stopSpinner: () => {}, addError: () => {} },
      translate: { instant: (key: string) => key },
      getTotalFee: () => '0',
      sendTransaction: send
    });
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
});
