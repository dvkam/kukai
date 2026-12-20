export function restoreInvokerFocus(targets: readonly (HTMLElement | undefined)[] = []): void {
  for (const target of targets) {
    if (!target?.isConnected || !target.getClientRects().length || target.closest('[hidden], [inert]')) continue;
    target.focus({ preventScroll: true });
    if (target.ownerDocument.activeElement === target) break;
  }
}

const focusableSelector =
  'button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled), a[href], [tabindex]:not([tabindex="-1"])';

export function wrapDialogFocus(event: KeyboardEvent): void {
  const dialog = event.currentTarget as HTMLDialogElement;
  const active = event.target as HTMLElement | null;
  if (!active || active.closest('dialog') !== dialog) return;
  const controls = Array.from(dialog.querySelectorAll<HTMLElement>(focusableSelector)).filter(
    (element) => element.tabIndex >= 0 && element.getClientRects().length && !element.closest('[hidden], [inert]')
  );
  if (!controls.length) return;
  const first = controls[0];
  const last = controls[controls.length - 1];
  if (active === (event.shiftKey ? first : last)) {
    event.preventDefault();
    (event.shiftKey ? last : first).focus();
  }
}
