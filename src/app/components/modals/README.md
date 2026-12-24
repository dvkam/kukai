# Wallet dialog contract

`dialog[walletDialog]` enforces the shared native `<dialog>` contract across wallet modals.

## Contract

- **Element**: Must be attached to a native `<dialog>` element; non-dialog substitutes such as `<div walletDialog="...">` are rejected by `tests/check-component-templates.mjs`.
- **`walletDialog: 'invoked' | 'external'`** (required):
  - `'invoked'`: Opened by a user-triggered control; pair with `InvokedDialog` and pass a `DialogInvocation` with a logical fallback chain (`focusAfterClose`) so entry/exit motion anchors to the invoker and dismissal restores focus even if the original invoker is removed.
  - `'external'`: Asynchronous prompt without a local trigger (e.g. incoming dApp signing or operation confirmation); opens without trigger-origin motion and restores prior focus on dismissal. Never interpret dismissal as approval, and block dismissal while a signing or broadcast request is already in flight.
- **`dialogLabelledBy: string`** (required): ID of the dialog's visible heading element, bound to `aria-labelledby`.
- **`(dialogDismiss): void`** (required): Emits when the browser fires `cancel` (Escape), calling `preventDefault()` so the component owns teardown, rejection emission, and focus restoration. Missing `(dialogDismiss)` on any `walletDialog` consumer is rejected by `tests/check-component-templates.mjs`.

## Keyboard, focus, and motion

- `Tab` and `Shift+Tab` wrap across all visible, enabled focusable descendants (`button`, `input`, `textarea`, `select`, `a[href]`, `[tabindex]`) owned by the active `<dialog>`, including wrapping from non-tabbable elements (`tabindex="-1"` headings or the dialog container), without interfering with nested `<dialog>` elements.
- `InvokedDialog` anchors scale/opacity transitions to the invoker's center, disables spatial motion when `prefers-reduced-motion: reduce` is set, and leaves the top layer immediately on dismissal so focus returns without waiting for exit animation.
- Semantic tokens in `src/scss/components/modals/invoked-dialog.scss`: `--dialog-surface`, `--dialog-text`, `--dialog-focus-ring`, `--dialog-scrim`.

## Example and callers

- Positive example: `src/app/components/modals/wallet-dialog.directive.spec.ts`
- Real callers: `confirm-send`, `operations`, `sign-expr`, `delegate`, `new-implicit`, `export-mnemonic`, `token-detail`.
- CI verification: `tests/check-component-templates.mjs` compiles consumers with `strictTemplates: true`, checks structural `<dialog>` + `(dialogDismiss)` usage across all templates, and asserts 8 compiler diagnostics + 2 structural misuse diagnostics on `tests/component-misuse.fixture.ts`.
