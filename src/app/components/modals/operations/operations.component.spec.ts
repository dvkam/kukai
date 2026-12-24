import { OperationsComponent } from './operations.component';

describe('OperationsComponent', () => {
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
});
