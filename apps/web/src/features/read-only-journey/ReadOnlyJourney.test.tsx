// @vitest-environment happy-dom

import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_SYNTHETIC_ACCOUNT, SYNTHETIC_ACCOUNTS } from '../../domain/syntheticData';
import { ReadOnlyJourney, type JourneyViewState } from './ReadOnlyJourney';

declare global {
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

describe('ReadOnlyJourney interactions', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement('div');
    document.body.append(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => {
      root.unmount();
    });
    container.remove();
    vi.restoreAllMocks();
  });

  const renderJourney = (
    initialState?: JourneyViewState,
    initialAccount = DEFAULT_SYNTHETIC_ACCOUNT
  ) => {
    act(() => {
      root.render(
        <ReadOnlyJourney
          {...(initialState !== undefined ? { initialState } : {})}
          initialAccount={initialAccount}
        />
      );
    });
  };

  const clickButtonContaining = (text: string) => {
    const buttons = container.querySelectorAll('button');
    let target: HTMLButtonElement | undefined;
    for (const button of buttons) {
      if (button.textContent.includes(text)) {
        target = button;
        break;
      }
    }
    expect(target).toBeDefined();
    act(() => {
      target?.click();
    });
  };

  const submitAddress = (value: string) => {
    const input = container.querySelector('#public-address-input');
    const form = container.querySelector('form');
    expect(input).toBeInstanceOf(HTMLInputElement);
    expect(form).toBeInstanceOf(HTMLFormElement);
    if (!(input instanceof HTMLInputElement) || !(form instanceof HTMLFormElement)) {
      return;
    }
    const descriptor = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
    act(() => {
      descriptor?.set?.call(input, value);
      input.dispatchEvent(new Event('input', { bubbles: true }));
      form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    });
  };

  it('shows the newest pending Tezos transaction first and updates all detail fields and live status when selecting another row', () => {
    renderJourney();

    const detailPanel = container.querySelector('#transaction-detail-panel');
    expect(detailPanel).not.toBeNull();
    expect(detailPanel?.textContent).toContain('Pending');
    expect(detailPanel?.textContent).toContain('Block / level7,418,390');
    expect(detailPanel?.textContent).toContain('-3.250000 XTZ');
    expect(detailPanel?.textContent).toContain('0.000405 XTZ');
    expect(detailPanel?.textContent).toContain(
      'op3z1yXwVu9tS7rQ5pN3nM1kK9jH7hG5fE3dC1bA9zY7xW5vU3t'
    );

    const timeElements = container.querySelectorAll('time');
    expect(timeElements.length).toBeGreaterThan(0);
    let allIsoValid = true;
    for (const element of timeElements) {
      if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z$/.test(element.getAttribute('datetime') ?? '')) {
        allIsoValid = false;
      }
    }
    expect(allIsoValid).toBe(true);

    const rowButtons = [...container.querySelectorAll('ul button')];
    expect(rowButtons).toHaveLength(4);
    expect(rowButtons[0]?.getAttribute('aria-label')).toBeNull();
    expect(rowButtons[0]?.getAttribute('aria-labelledby')).toBe('tx-row-label-tx-tz-04');
    expect(rowButtons[0]?.textContent).toContain('Pending');
    expect(rowButtons[0]?.textContent).not.toContain('Confirmed');
    expect(rowButtons[0]?.textContent).toContain('Tezos (synthetic)');
    expect(rowButtons[0]?.textContent).toContain('To tz1aSkwE...NuzFK6');
    expect(rowButtons[0]?.textContent).not.toContain('From tz1aSkwE...NuzFK6');

    const receivedRow = rowButtons[1];
    expect(receivedRow).toBeInstanceOf(HTMLButtonElement);
    expect(receivedRow?.textContent).toContain('Confirmed');
    expect(receivedRow?.textContent).not.toContain('Pending');
    expect(receivedRow?.textContent).toContain('From tz1aSkwE...NuzFK6');
    expect(receivedRow?.textContent).not.toContain('To tz1aSkwE...NuzFK6');
    act(() => {
      if (receivedRow instanceof HTMLButtonElement) {
        receivedRow.click();
      }
    });

    expect(receivedRow?.getAttribute('aria-pressed')).toBe('true');
    expect(detailPanel?.textContent).toContain('Confirmed');
    expect(detailPanel?.textContent).not.toContain('Pending');
    expect(detailPanel?.textContent).toContain('Block / level7,418,220');
    expect(detailPanel?.textContent).toContain('+42.500000 XTZ');
    expect(detailPanel?.textContent).toContain('Fromtz1aSkwEot3L2kmUvcoxzjMomb9mvBNuzFK6');
    expect(detailPanel?.textContent).toContain('Totz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcjb');
    expect(detailPanel?.textContent).toContain(
      'oo7x9kLmPq2vR5sT8wY1zB4nC6dF3gH2jK2mN5pQ8rS1tU4vW7x'
    );

    const liveOutput = container.querySelector('output[aria-live="polite"]');
    expect(liveOutput?.textContent).toContain('Selected Received +42.500000 XTZ');
  });

  it('submits a valid address, rejects an invalid address, and moves focus to the result heading', () => {
    renderJourney();

    submitAddress('invalid-address');
    const alert = container.querySelector('[role="alert"]');
    expect(alert?.textContent).toContain('Unrecognized public address format');
    expect(container.textContent).toContain(DEFAULT_SYNTHETIC_ACCOUNT.address);

    const evmAccount = SYNTHETIC_ACCOUNTS[1];
    expect(evmAccount).toBeDefined();
    submitAddress(evmAccount?.address ?? '');
    expect(container.textContent).toContain('Ethereum / Base (synthetic)');
    expect(container.textContent).toContain('+0.4500 ETH');
    expect(document.activeElement?.id).toBe('tx-history-heading');

    submitAddress('KT1PWx2mnDueood7fEmfbBDKx1D9BAnnXitn');
    expect(container.textContent).toContain('No synthetic sample data for this address');
    expect(container.textContent).toContain('Only the address format was checked');
    expect(document.activeElement?.id).toBe('state-empty-heading');
  });

  it('recovers from Offline and Error states via Retry and from Empty via Open Tezos sample without dropping focus to body', () => {
    renderJourney('offline');
    clickButtonContaining('Retry');
    expect(container.querySelector('#tx-history-heading')).not.toBeNull();
    expect(document.activeElement?.id).toBe('tx-history-heading');
    expect(container.querySelector('output[aria-live="polite"]')?.textContent).toContain(
      'Loaded 4 synthetic transactions'
    );

    clickButtonContaining('Error');
    expect(container.querySelector('[role="alert"]')).not.toBeNull();
    clickButtonContaining('Retry');
    expect(document.activeElement?.id).toBe('tx-history-heading');

    clickButtonContaining('Empty address sample');
    expect(container.textContent).toContain('No synthetic sample data for this address');
    clickButtonContaining('Open Tezos sample with history');
    expect(document.activeElement?.id).toBe('tx-history-heading');
    expect(container.textContent).toContain(DEFAULT_SYNTHETIC_ACCOUNT.address);
  });

  it('moves focus to the transaction detail heading when selecting a row on a narrow viewport', () => {
    const originalMatchMedia = window.matchMedia.bind(window);
    vi.spyOn(window, 'matchMedia').mockImplementation((query: string): MediaQueryList => {
      const base = originalMatchMedia(query);
      Object.defineProperty(base, 'matches', { value: query.includes('55.999rem') });
      return base;
    });

    renderJourney();
    const rowButtons = [...container.querySelectorAll('ul button')];
    const secondRow = rowButtons[1];
    expect(secondRow).toBeInstanceOf(HTMLButtonElement);
    act(() => {
      if (secondRow instanceof HTMLButtonElement) {
        secondRow.click();
      }
    });

    expect(document.activeElement?.id).toBe('tx-detail-heading');
  });
});
