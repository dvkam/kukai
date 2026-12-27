import { abbreviateAddress, formatNetworkLabel } from '../../domain/address';
import type { SyntheticTransaction } from '../../domain/syntheticData';
import styles from './TransactionList.module.css';

type TransactionListProps = Readonly<{
  address: string;
  transactions: readonly SyntheticTransaction[];
  selectedId: string | null;
  onSelectTransaction: (transactionId: string) => void;
}>;

export function TransactionList({
  address,
  transactions,
  selectedId,
  onSelectTransaction
}: TransactionListProps) {
  return (
    <section className={styles.card} aria-labelledby="tx-history-heading">
      <div className={styles.header}>
        <h2 className={styles.heading} id="tx-history-heading" tabIndex={-1}>
          Transaction history
        </h2>
        <p className={styles.subtitle}>
          {transactions.length} synthetic {transactions.length === 1 ? 'entry' : 'entries'} for{' '}
          <code className={styles.addressCode}>{abbreviateAddress(address)}</code>
        </p>
      </div>

      <ul className={styles.list}>
        {transactions.map((transaction) => {
          const isSelected = transaction.id === selectedId;
          const counterparty =
            transaction.direction === 'received' ? transaction.from : transaction.to;
          const directionPrefix = transaction.direction === 'received' ? 'From' : 'To';
          const labelId = `tx-row-label-${transaction.id}`;

          return (
            <li key={transaction.id} className={styles.item}>
              <button
                type="button"
                className={isSelected ? styles.rowButtonSelected : styles.rowButton}
                aria-labelledby={labelId}
                aria-pressed={isSelected}
                aria-controls="transaction-detail-panel"
                onClick={() => {
                  onSelectTransaction(transaction.id);
                }}
              >
                <span id={labelId} className={styles.rowContent}>
                  <span className={styles.rowTop}>
                    <span className={styles.kind}>{transaction.kindLabel}</span>
                    <span className={styles.amount}>
                      {transaction.amount} {transaction.symbol}
                    </span>
                  </span>

                  <span className={styles.rowMeta}>
                    <span className={styles.counterparty}>
                      {directionPrefix} {abbreviateAddress(counterparty)}
                    </span>
                    <span
                      className={
                        transaction.status === 'confirmed'
                          ? styles.statusConfirmed
                          : styles.statusPending
                      }
                    >
                      {transaction.status === 'confirmed' ? 'Confirmed' : 'Pending'}
                    </span>
                  </span>

                  <span className={styles.rowFooter}>
                    <span>{formatNetworkLabel(transaction.network)}</span>
                    <time dateTime={transaction.timestampIso}>{transaction.timestampUtc}</time>
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
