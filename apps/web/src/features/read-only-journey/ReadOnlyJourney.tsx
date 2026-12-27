import { useState } from 'react';
import { flushSync } from 'react-dom';
import { abbreviateAddress, formatNetworkLabel, validatePublicAddress } from '../../domain/address';
import {
  DEFAULT_SYNTHETIC_ACCOUNT,
  EMPTY_SYNTHETIC_ACCOUNT,
  SYNTHETIC_ACCOUNTS,
  lookupSyntheticAccount,
  type SyntheticAccountRecord
} from '../../domain/syntheticData';
import { AddressLookupForm } from './AddressLookupForm';
import { JourneyStatePanel } from './JourneyStatePanel';
import styles from './ReadOnlyJourney.module.css';
import { TransactionDetail } from './TransactionDetail';
import { TransactionList } from './TransactionList';

export type JourneyViewState = 'ready' | 'loading' | 'empty' | 'offline' | 'error';

type ReadOnlyJourneyProps = Readonly<{
  initialState?: JourneyViewState;
  initialAccount?: SyntheticAccountRecord;
}>;

const VIEW_STATES: readonly Readonly<{ id: JourneyViewState; label: string }>[] = [
  { id: 'ready', label: 'Ready' },
  { id: 'loading', label: 'Loading' },
  { id: 'empty', label: 'Empty' },
  { id: 'offline', label: 'Offline' },
  { id: 'error', label: 'Error' }
];

const NARROW_VIEWPORT_QUERY = '(max-width: 55.999rem)';

function isNarrowViewport(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia(NARROW_VIEWPORT_QUERY).matches
  );
}

function focusElementById(id: string): void {
  if (typeof document === 'undefined') {
    return;
  }
  const element = document.getElementById(id);
  if (element instanceof HTMLElement) {
    element.focus();
  }
}

export function ReadOnlyJourney({
  initialState = 'ready',
  initialAccount = DEFAULT_SYNTHETIC_ACCOUNT
}: ReadOnlyJourneyProps) {
  const [account, setAccount] = useState<SyntheticAccountRecord>(initialAccount);
  const [inputValue, setInputValue] = useState<string>(initialAccount.address);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [viewState, setViewState] = useState<JourneyViewState>(initialState);
  const [selectedTransactionId, setSelectedTransactionId] = useState<string | null>(
    initialAccount.transactions[0]?.id ?? null
  );
  const [statusAnnouncement, setStatusAnnouncement] = useState<string>('');

  const openValidatedAddress = (rawAddress: string, focusResult: boolean) => {
    const result = validatePublicAddress(rawAddress);
    if (!result.valid) {
      setValidationError(result.reason);
      return;
    }

    const nextAccount = lookupSyntheticAccount(result.normalized, result.network);
    const nextState: JourneyViewState = nextAccount.transactions.length === 0 ? 'empty' : 'ready';
    const announcement =
      nextAccount.transactions.length === 0
        ? `No synthetic sample data for ${abbreviateAddress(nextAccount.address)}.`
        : `Loaded ${String(nextAccount.transactions.length)} synthetic transactions for ${abbreviateAddress(nextAccount.address)}.`;

    flushSync(() => {
      setValidationError(null);
      setAccount(nextAccount);
      setInputValue(nextAccount.address);
      setSelectedTransactionId(nextAccount.transactions[0]?.id ?? null);
      setViewState(nextState);
      setStatusAnnouncement(announcement);
    });

    if (focusResult) {
      focusElementById(nextState === 'ready' ? 'tx-history-heading' : 'state-empty-heading');
    }
  };

  const handleOpenDefaultSample = () => {
    openValidatedAddress(DEFAULT_SYNTHETIC_ACCOUNT.address, true);
  };

  const handleRetry = () => {
    const nextState: JourneyViewState = account.transactions.length === 0 ? 'empty' : 'ready';
    const announcement =
      nextState === 'ready'
        ? `Loaded ${String(account.transactions.length)} synthetic transactions for ${abbreviateAddress(account.address)}.`
        : `No synthetic sample data for ${abbreviateAddress(account.address)}.`;

    flushSync(() => {
      setViewState(nextState);
      setStatusAnnouncement(announcement);
    });

    focusElementById(nextState === 'ready' ? 'tx-history-heading' : 'state-empty-heading');
  };

  const handleSelectTransaction = (transactionId: string) => {
    const chosen = account.transactions.find((item) => item.id === transactionId);
    const announcement =
      chosen === undefined
        ? ''
        : `Selected ${chosen.kindLabel} ${chosen.amount} ${chosen.symbol}, ${chosen.status}, ${chosen.timestampUtc}.`;

    flushSync(() => {
      setSelectedTransactionId(transactionId);
      setStatusAnnouncement(announcement);
    });

    if (isNarrowViewport()) {
      focusElementById('tx-detail-heading');
    }
  };

  const effectiveState: JourneyViewState =
    viewState === 'ready' && account.transactions.length === 0 ? 'empty' : viewState;

  const selectedTransaction =
    account.transactions.find((item) => item.id === selectedTransactionId) ??
    account.transactions[0] ??
    null;

  return (
    <div className={styles.page}>
      <a className={styles.skipLink} href="#main-content">
        Skip to main content
      </a>

      <output className={styles.srOnly} aria-live="polite" aria-atomic="true">
        {statusAnnouncement}
      </output>

      <header className={styles.header}>
        <div className={styles.headerInner}>
          <p className={styles.provisionalBanner} role="note">
            Provisional layout and navigation until G1 concept selection (#11). Read-only synthetic
            data only.
          </p>
          <h1 className={styles.title}>Public address activity</h1>
          <p className={styles.accountSummary}>
            Inspecting <code className={styles.addressCode}>{account.address}</code> ·{' '}
            {formatNetworkLabel(account.network)}
          </p>
        </div>
      </header>

      <nav className={styles.stateNav} aria-label="Provisional journey states">
        <span className={styles.stateNavLabel}>Preview state:</span>
        <div className={styles.stateButtons}>
          {VIEW_STATES.map((item) => {
            const isActive = effectiveState === item.id;
            return (
              <button
                key={item.id}
                type="button"
                className={isActive ? styles.stateButtonActive : styles.stateButton}
                aria-pressed={isActive}
                onClick={() => {
                  if (item.id === 'ready' && account.transactions.length === 0) {
                    openValidatedAddress(DEFAULT_SYNTHETIC_ACCOUNT.address, false);
                    return;
                  }
                  if (item.id === 'empty' && account.transactions.length > 0) {
                    openValidatedAddress(EMPTY_SYNTHETIC_ACCOUNT.address, false);
                    return;
                  }
                  setViewState(item.id);
                  setStatusAnnouncement(`Previewing ${item.label.toLowerCase()} state.`);
                }}
              >
                {item.label}
              </button>
            );
          })}
        </div>
      </nav>

      <main className={styles.main} id="main-content" tabIndex={-1}>
        <AddressLookupForm
          inputValue={inputValue}
          activeAddress={account.address}
          validationError={validationError}
          sampleAccounts={SYNTHETIC_ACCOUNTS}
          onInputChange={(nextValue) => {
            setInputValue(nextValue);
            if (validationError !== null) {
              setValidationError(null);
            }
          }}
          onSubmitAddress={() => {
            openValidatedAddress(inputValue, true);
          }}
          onSelectSample={(address) => {
            openValidatedAddress(address, true);
          }}
        />

        {effectiveState === 'ready' && selectedTransaction !== null ? (
          <div className={styles.workspace}>
            <TransactionList
              address={account.address}
              transactions={account.transactions}
              selectedId={selectedTransaction.id}
              onSelectTransaction={handleSelectTransaction}
            />
            <TransactionDetail transaction={selectedTransaction} />
          </div>
        ) : (
          <JourneyStatePanel
            state={effectiveState === 'ready' ? 'empty' : effectiveState}
            address={account.address}
            onRetry={handleRetry}
            onOpenSample={handleOpenDefaultSample}
          />
        )}
      </main>
    </div>
  );
}
