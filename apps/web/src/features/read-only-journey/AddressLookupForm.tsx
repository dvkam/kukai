import type { SyntheticAccountRecord } from '../../domain/syntheticData';
import styles from './AddressLookupForm.module.css';

type AddressLookupFormProps = Readonly<{
  inputValue: string;
  activeAddress: string;
  validationError: string | null;
  sampleAccounts: readonly SyntheticAccountRecord[];
  onInputChange: (nextValue: string) => void;
  onSubmitAddress: () => void;
  onSelectSample: (address: string) => void;
}>;

type ReadonlySubmitEvent = Readonly<{
  preventDefault: () => void;
}>;

type ReadonlyInputChangeEvent = Readonly<{
  currentTarget: Readonly<{
    value: string;
  }>;
}>;

export function AddressLookupForm({
  inputValue,
  activeAddress,
  validationError,
  sampleAccounts,
  onInputChange,
  onSubmitAddress,
  onSelectSample
}: AddressLookupFormProps) {
  const handleSubmit = (event: ReadonlySubmitEvent) => {
    event.preventDefault();
    onSubmitAddress();
  };

  const handleInputChange = (event: ReadonlyInputChangeEvent) => {
    onInputChange(event.currentTarget.value);
  };

  const hasError = validationError !== null;
  const describedBy = hasError ? 'address-input-hint address-input-error' : 'address-input-hint';

  return (
    <section className={styles.card} aria-labelledby="address-lookup-heading">
      <h2 className={styles.heading} id="address-lookup-heading">
        Open a public address
      </h2>

      <form className={styles.form} onSubmit={handleSubmit} noValidate>
        <label className={styles.label} htmlFor="public-address-input">
          Public address
        </label>
        <div className={styles.inputRow}>
          <input
            id="public-address-input"
            className={styles.input}
            type="text"
            value={inputValue}
            onChange={handleInputChange}
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            placeholder="tz1... or 0x..."
            aria-invalid={hasError}
            aria-describedby={describedBy}
          />
          <button className={styles.submitButton} type="submit">
            Inspect address
          </button>
        </div>

        <p className={styles.hint} id="address-input-hint">
          Read-only synthetic lookup. Checks address format only; checksums are not verified until
          live providers are connected.
        </p>

        {hasError ? (
          <p className={styles.errorText} id="address-input-error" role="alert">
            {validationError}
          </p>
        ) : null}
      </form>

      <fieldset className={styles.samples}>
        <legend className={styles.samplesLabel}>Synthetic sample addresses</legend>
        <div className={styles.sampleButtons}>
          {sampleAccounts.map((sample) => {
            const isActive = sample.address === activeAddress;
            return (
              <button
                key={sample.address}
                type="button"
                className={isActive ? styles.sampleButtonActive : styles.sampleButton}
                aria-pressed={isActive}
                onClick={() => {
                  onSelectSample(sample.address);
                }}
              >
                {sample.label}
              </button>
            );
          })}
        </div>
      </fieldset>
    </section>
  );
}
