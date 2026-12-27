import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { DEFAULT_SYNTHETIC_ACCOUNT, EMPTY_SYNTHETIC_ACCOUNT } from '../../domain/syntheticData';
import { ReadOnlyJourney } from './ReadOnlyJourney';

describe('ReadOnlyJourney', () => {
  it('renders the provisional banner, public address history, and selected transaction detail', () => {
    const markup = renderToStaticMarkup(<ReadOnlyJourney />);

    expect(markup).toContain('Provisional layout and navigation until G1 concept selection (#11).');
    expect(markup).toContain('Skip to main content');
    expect(markup).toContain('Public address activity');
    expect(markup).toContain(DEFAULT_SYNTHETIC_ACCOUNT.address);
    expect(markup).toContain('Transaction history');
    expect(markup).toContain('Transaction detail');
    expect(markup).toContain('oo7x9kLmPq2vR5sT8wY1zB4nC6dF3gH0jK2mN5pQ8rS1tU4vW7x');
    expect(markup).toContain('+42.500000 XTZ');
    expect(markup).toContain('Read-only synthetic inspection.');
  });

  it('renders loading, empty, offline, and error states with accessible roles', () => {
    const loadingMarkup = renderToStaticMarkup(<ReadOnlyJourney initialState="loading" />);
    expect(loadingMarkup).toContain('aria-busy="true"');
    expect(loadingMarkup).toContain('Loading address history');

    const emptyMarkup = renderToStaticMarkup(
      <ReadOnlyJourney initialState="empty" initialAccount={EMPTY_SYNTHETIC_ACCOUNT} />
    );
    expect(emptyMarkup).toContain('No transactions recorded');
    expect(emptyMarkup).toContain('Open Tezos sample with history');

    const offlineMarkup = renderToStaticMarkup(<ReadOnlyJourney initialState="offline" />);
    expect(offlineMarkup).toContain('<output');
    expect(offlineMarkup).toContain('Offline');
    expect(offlineMarkup).toContain('Retry');

    const errorMarkup = renderToStaticMarkup(<ReadOnlyJourney initialState="error" />);
    expect(errorMarkup).toContain('role="alert"');
    expect(errorMarkup).toContain('Could not load transaction history');
    expect(errorMarkup).toContain('Retry');
  });
});
