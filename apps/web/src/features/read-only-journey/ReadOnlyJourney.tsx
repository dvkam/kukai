import { useState } from 'react';
import { formatNetworkLabel, validatePublicAddress } from '../../domain/address';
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

  const openValidatedAddress = (rawAddress: string) => {
    const result = validatePublicAddress(rawAddress);
    if (!result.valid) {
      setValidationError(result.reason);
      return;
    }

    const nextAccount = lookupSyntheticAccount(result.normalized, result.network);
    setValidationError(null);
    setAccount(nextAccount);
    setInputValue(nextAccount.address);
    setSelectedTransactionId(nextAccount.transactions[0]?.id ?? null);
    setViewState(nextAccount.transactions.length === 0 ? 'empty' : 'ready');
  };

  const handleOpenDefaultSample = () => {
    openValidatedAddress(DEFAULT_SYNTHETIC_ACCOUNT.address);
  };

  const handleRetry = () => {
    setViewState(account.transactions.length === 0 ? 'empty' : 'ready');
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
                    handleOpenDefaultSample();
                    return;
                  }
                  if (item.id === 'empty' && account.transactions.length > 0) {
                    openValidatedAddress(EMPTY_SYNTHETIC_ACCOUNT.address);
                    return;
                  }
                  setViewState(item.id);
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
            openValidatedAddress(inputValue);
          }}
          onSelectSample={(address) => {
            openValidatedAddress(address);
          }}
        />

        {effectiveState === 'ready' && selectedTransaction !== null ? (
          <div className={styles.workspace}>
            <TransactionList
              address={account.address}
              transactions={account.transactions}
              selectedId={selectedTransaction.id}
              onSelectTransaction={(transactionId) => {
                setSelectedTransactionId(transactionId);
              }}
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
