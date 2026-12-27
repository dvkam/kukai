import styles from './JourneyStatePanel.module.css';

export type NonReadyJourneyState = 'loading' | 'empty' | 'offline' | 'error';

type JourneyStatePanelProps = Readonly<{
  state: NonReadyJourneyState;
  address: string;
  onRetry: () => void;
  onOpenSample: () => void;
}>;

export function JourneyStatePanel({
  state,
  address,
  onRetry,
  onOpenSample
}: JourneyStatePanelProps) {
  if (state === 'loading') {
    return (
      <section
        className={styles.panel}
        aria-live="polite"
        aria-busy="true"
        aria-labelledby="state-loading-heading"
      >
        <output className={styles.statusOutput}>
          <h2 className={styles.heading} id="state-loading-heading">
            Loading address history
          </h2>
          <p className={styles.body}>
            Fetching synthetic transaction history for{' '}
            <code className={styles.code}>{address}</code>.
          </p>
        </output>
        <div className={styles.skeletonList} aria-hidden="true">
          <div className={styles.skeletonRow} />
          <div className={styles.skeletonRow} />
          <div className={styles.skeletonRow} />
        </div>
      </section>
    );
  }

  if (state === 'empty') {
    return (
      <section className={styles.panel} aria-live="polite" aria-labelledby="state-empty-heading">
        <output className={styles.statusOutput}>
          <h2 className={styles.heading} id="state-empty-heading">
            No transactions recorded
          </h2>
          <p className={styles.body}>
            The synthetic history for <code className={styles.code}>{address}</code> is empty.
          </p>
        </output>
        <div className={styles.actions}>
          <button className={styles.secondaryButton} type="button" onClick={onOpenSample}>
            Open Tezos sample with history
          </button>
        </div>
      </section>
    );
  }

  if (state === 'offline') {
    return (
      <section
        className={styles.panelWarning}
        aria-live="polite"
        aria-labelledby="state-offline-heading"
      >
        <output className={styles.statusOutput}>
          <h2 className={styles.heading} id="state-offline-heading">
            Offline
          </h2>
          <p className={styles.body}>
            No connection is available to load history for{' '}
            <code className={styles.code}>{address}</code>. Reconnect and try again.
          </p>
        </output>
        <div className={styles.actions}>
          <button className={styles.primaryButton} type="button" onClick={onRetry}>
            Retry
          </button>
        </div>
      </section>
    );
  }

  return (
    <section className={styles.panelError} role="alert" aria-labelledby="state-error-heading">
      <h2 className={styles.heading} id="state-error-heading">
        Could not load transaction history
      </h2>
      <p className={styles.body}>
        The synthetic data source returned an error for{' '}
        <code className={styles.code}>{address}</code>. No account data was modified.
      </p>
      <div className={styles.actions}>
        <button className={styles.primaryButton} type="button" onClick={onRetry}>
          Retry
        </button>
      </div>
    </section>
  );
}
