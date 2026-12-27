import { Subject } from 'rxjs';
import { OperationsComponent } from './operations.component';
import { ModalComponent } from '../modal.component';

describe('OperationsComponent', () => {
  afterEach(() => {
    ModalComponent.currentModel.next({ name: '', data: null });
  });

  it('stops the spinner when the fee data cannot be loaded, so that later requests can be dismissed', async () => {
    const messageService = {
      spinnerOn: false,
      startSpinner: async () => void (messageService.spinnerOn = true),
      stopSpinner: async () => void (messageService.spinnerOn = false)
    };
    const component = { messageService, account: {}, estimateService: { preLoadData: () => Promise.reject(new Error('offline')) } };

    await expectAsync(OperationsComponent.prototype.estimateFees.call(component as any)).toBeRejectedWithError('offline');
    expect(messageService.spinnerOn).toBeFalse();
  });

  it('emits null rejection on dismissal when idle, and blocks dismissal while signing is in flight', () => {
    const emitted: Array<string | null> = [];
    const component: any = {
      name: 'operations',
      isOpen: true,
      operations: [{ kind: 'transaction' }],
      messageService: { spinnerOn: true },
      operationResponse: { emit: (value: string | null) => emitted.push(value) },
      close: jasmine.createSpy('close').and.callFake(() => {
        component.isOpen = false;
      }),
      reset: jasmine.createSpy('reset')
    };

    OperationsComponent.prototype.closeModalAction.call(component, null);
    expect(component.isOpen).toBeTrue();
    expect(emitted).toEqual([]);

    component.messageService.spinnerOn = false;
    OperationsComponent.prototype.closeModalAction.call(component, null);
    expect(component.isOpen).toBeFalse();
    expect(emitted).toEqual([null]);
  });

  it('rejects a dApp operation immediately without estimating or replacing an already-open own confirmation', () => {
    ModalComponent.currentModel.next({ name: 'confirm-send', data: null });
    spyOn(ModalComponent, 'hasOwnConfirmationBusy').and.returnValue(true);
    const emitted: any[] = [];
    const estimateFees = jasmine.createSpy('estimateFees');
    const openModal = jasmine.createSpy('openModal');
    const addWarning = jasmine.createSpy('addWarning');
    const component: any = {
      name: 'operation',
      destroyed: false,
      externalRequest: {
        selectedAccount: { pkh: 'tz1Source', pk: 'edpk' },
        operationRequest: { operationDetails: [{ kind: 'origination', balance: '0', script: { code: [], storage: [] } }] }
      },
      messageService: { addWarning },
      operationResponse: { emit: (value: any) => emitted.push(value) },
      estimateFees,
      openModal,
      reset: jasmine.createSpy('reset')
    };

    OperationsComponent.prototype.ngOnChanges.call(component, {});

    expect(emitted).toEqual([null]);
    expect(addWarning).toHaveBeenCalled();
    expect(estimateFees).not.toHaveBeenCalled();
    expect(openModal).not.toHaveBeenCalled();
    expect(ModalComponent.currentModel.value.name).toBe('confirm-send');
  });

  it('rejects a dApp operation if the user opens their own confirmation while fees are being estimated', async () => {
    let ownBusy = false;
    spyOn(ModalComponent, 'hasOwnConfirmationBusy').and.callFake(() => ownBusy);
    let resolveEstimate!: (ok: boolean) => void;
    const emitted: any[] = [];
    const openModal = jasmine.createSpy('openModal');
    const addWarning = jasmine.createSpy('addWarning');
    const reset = jasmine.createSpy('reset');
    const component: any = {
      name: 'operation',
      destroyed: false,
      externalRequest: {
        selectedAccount: { pkh: 'tz1Source', pk: 'edpk' },
        operationRequest: { operationDetails: [{ kind: 'origination', balance: '0', script: { code: [], storage: [] } }] }
      },
      messageService: { addWarning },
      subjectService: { beaconResponse: new Subject<boolean>() },
      operationResponse: { emit: (value: any) => emitted.push(value) },
      estimateFees: () => new Promise<boolean>((resolve) => (resolveEstimate = resolve)),
      openModal,
      reset
    };

    OperationsComponent.prototype.ngOnChanges.call(component, {});
    // User opens their own confirmation while the dApp operation is still estimating.
    ownBusy = true;
    ModalComponent.currentModel.next({ name: 'confirm-send', data: null });
    resolveEstimate(true);
    await Promise.resolve();
    await Promise.resolve();

    expect(emitted).toEqual([null]);
    expect(addWarning).toHaveBeenCalled();
    expect(openModal).not.toHaveBeenCalled();
    expect(reset).toHaveBeenCalledTimes(2);
    expect(ModalComponent.currentModel.value.name).toBe('confirm-send');
  });

  it('aborts before opening if another tab resolves or rejects the request during fee estimation', async () => {
    for (const [signal, expectedEmit] of [
      [false, ''],
      [true, 'silent']
    ] as const) {
      const beaconResponse = new Subject<boolean>();
      let resolveEstimate!: (ok: boolean) => void;
      const emitted: any[] = [];
      const openModal = jasmine.createSpy('openModal');
      const component: any = {
        name: 'operation',
        isOpen: false,
        destroyed: false,
        operations: [],
        externalRequest: {
          selectedAccount: { pkh: 'tz1Source', pk: 'edpk' },
          operationRequest: { operationDetails: [{ kind: 'origination', balance: '0', script: { code: [], storage: [] } }] }
        },
        messageService: { spinnerOn: false, addWarning: jasmine.createSpy('addWarning') },
        subjectService: { beaconResponse },
        operationResponse: { emit: (value: any) => emitted.push(value) },
        estimateFees: () => new Promise<boolean>((resolve) => (resolveEstimate = resolve)),
        openModal,
        close: jasmine.createSpy('close'),
        reset: jasmine.createSpy('reset').and.callFake(() => {
          component.operations = [];
          component.syncSub?.unsubscribe();
          component.syncSub = undefined;
        }),
        closeModalAction: OperationsComponent.prototype.closeModalAction
      };

      OperationsComponent.prototype.ngOnChanges.call(component, {});
      beaconResponse.next(signal);
      resolveEstimate(true);
      await Promise.resolve();
      await Promise.resolve();

      expect(openModal).not.toHaveBeenCalled();
      expect(emitted).toEqual([expectedEmit]);
    }
  });
});
