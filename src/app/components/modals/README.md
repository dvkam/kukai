# Wallet dialog contract

`dialog[walletDialog]` enforces the shared native `<dialog>` contract across wallet modals.

## Contract

- **Element**: Must be attached to a native `<dialog>` element; non-dialog substitutes such as `<div>` fail strict template compilation.
- **`walletDialog: 'invoked' | 'external'`** (required):
  - `'invoked'`: Opened by a user-triggered control; pair with `InvokedDialog` and pass a `DialogInvocation` so entry/exit motion anchors to the invoker and dismissal restores focus to the invoker (or its fallback).
  - `'external'`: Asynchronous prompt without a local trigger (e.g. incoming dApp signing or operation confirmation); opens without trigger-origin motion and restores prior focus on dismissal. Never interpret dismissal as approval.
- **`dialogLabelledBy: string`** (required): ID of the dialog's visible heading element, bound to `aria-labelledby`.
- **`(dialogDismiss): void`**: Emits when the browser fires `cancel` (Escape), calling `preventDefault()` so the component owns teardown, rejection emission, and focus restoration.

## Keyboard, focus, and motion

- `Tab` and `Shift+Tab` wrap across all visible, enabled focusable descendants (`button`, `input`, `textarea`, `select`, `a[href]`, `[tabindex]`) owned by the active `<dialog>`, without interfering with nested `<dialog>` elements.
- `InvokedDialog` anchors scale/opacity transitions to the invoker's center, disables spatial motion when `prefers-reduced-motion: reduce` is set, and leaves the top layer immediately on dismissal so focus returns without waiting for exit animation.
- Semantic tokens in `src/scss/components/modals/invoked-dialog.scss`: `--dialog-surface`, `--dialog-text`, `--dialog-focus-ring`, `--dialog-scrim`.

## Example and callers

- Positive example: `src/app/components/modals/wallet-dialog.directive.spec.ts`
- Real callers: `confirm-send`, `operations`, `sign-expr`, `delegate`, `new-implicit`, `export-mnemonic`, `token-detail`.
- CI verification: `tests/check-component-templates.mjs` compiles consumers with `strictTemplates: true` and asserts expected diagnostics on `tests/component-misuse.fixture.ts`.
