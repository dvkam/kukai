import { formatNetworkLabel } from '../../domain/address';
import type { SyntheticTransaction } from '../../domain/syntheticData';
import styles from './TransactionDetail.module.css';

type TransactionDetailProps = Readonly<{
  transaction: SyntheticTransaction;
}>;

export function TransactionDetail({ transaction }: TransactionDetailProps) {
  return (
    <section
      id="transaction-detail-panel"
      className={styles.card}
      aria-labelledby="tx-detail-heading"
    >
      <div className={styles.header}>
        <div>
          <h2 className={styles.heading} id="tx-detail-heading" tabIndex={-1}>
            Transaction detail
          </h2>
          <p className={styles.summary}>{transaction.summary}</p>
        </div>
        <span
          className={
            transaction.status === 'confirmed' ? styles.statusConfirmed : styles.statusPending
          }
        >
          {transaction.status === 'confirmed' ? 'Confirmed' : 'Pending'}
        </span>
      </div>

      <dl className={styles.definitionList}>
        <div className={styles.row}>
          <dt className={styles.term}>Action</dt>
          <dd className={styles.value}>{transaction.kindLabel}</dd>
        </div>

        <div className={styles.row}>
          <dt className={styles.term}>Amount</dt>
          <dd className={styles.valueMono}>
            {transaction.amount} {transaction.symbol}
          </dd>
        </div>

        <div className={styles.row}>
          <dt className={styles.term}>Network fee</dt>
          <dd className={styles.valueMono}>{transaction.fee}</dd>
        </div>

        <div className={styles.row}>
          <dt className={styles.term}>Network</dt>
          <dd className={styles.value}>{formatNetworkLabel(transaction.network)}</dd>
        </div>

        <div className={styles.row}>
          <dt className={styles.term}>Timestamp</dt>
          <dd className={styles.value}>
            <time dateTime={transaction.timestampIso}>{transaction.timestampUtc}</time>
          </dd>
        </div>

        <div className={styles.row}>
          <dt className={styles.term}>Block / level</dt>
          <dd className={styles.valueMono}>{transaction.blockNumber.toLocaleString('en-US')}</dd>
        </div>

        <div className={styles.row}>
          <dt className={styles.term}>From</dt>
          <dd className={styles.valueMono}>{transaction.from}</dd>
        </div>

        <div className={styles.row}>
          <dt className={styles.term}>To</dt>
          <dd className={styles.valueMono}>{transaction.to}</dd>
        </div>

        <div className={styles.row}>
          <dt className={styles.term}>Transaction hash</dt>
          <dd className={styles.valueMono}>{transaction.hash}</dd>
        </div>
      </dl>

      <p className={styles.notice}>
        Read-only synthetic inspection. Signing, broadcast, and key actions are excluded in this
        milestone.
      </p>
    </section>
  );
}
