/**
 * Focus return for Canvas dialogs that are mounted with `v-if` and render
 * AppDialog with a hard-coded `open=true` (QA256 P2-1: Angle / Text / ImageInfo).
 *
 * AppDialog restores its `previousFocus` only when its `open` prop transitions
 * true -> false. These wrappers are unmounted by the parent's `v-if` in the same
 * patch, so that watcher never runs and focus falls back to `<body>`. Capturing
 * the opener during setup and refocusing it after the closed modal has left the
 * DOM fixes that without changing any dialog's mount/open/request lifecycle.
 *
 * Kept dependency-free (no Vue, no DOM globals at import time) so the rules can
 * be asserted with plain Node tests.
 */

export interface DialogFocusTarget {
  focus(): void
  readonly isConnected: boolean
}

export interface DialogFocusReturn {
  /** Element captured when the dialog started opening, or null when unusable. */
  readonly opener: DialogFocusTarget | null
  /** Call from the wrapper's onBeforeUnmount. */
  restore(): void
}

function focusableTarget(value: DialogFocusTarget | null | undefined): DialogFocusTarget | null {
  if (!value) return null
  if (typeof value.focus !== 'function' || typeof value.isConnected !== 'boolean') return null
  return value
}

/**
 * Build a focus-return handle from a captured opener. Restore is deferred to a
 * microtask so it runs after Vue has removed the closed modal from the DOM; if
 * the opener was removed meanwhile, or another modal is still open, it is
 * skipped instead of stealing focus.
 */
export function dialogFocusReturn(opener: DialogFocusTarget | null | undefined): DialogFocusReturn {
  const target = focusableTarget(opener)
  return {
    opener: target,
    restore(): void {
      if (!target) return
      const run = (): void => {
        if (!target.isConnected) return
        if (typeof document !== 'undefined' && document.querySelector('.up-modal')) return
        target.focus()
      }
      if (typeof queueMicrotask === 'function') queueMicrotask(run)
      else Promise.resolve().then(run)
    },
  }
}

/**
 * Capture `document.activeElement` during component setup. Called from the
 * dialog's `<script setup>` while the trigger button is still focused (before
 * AppDialog moves focus into the panel). `<body>` / non-focusable elements are
 * treated as "no opener".
 */
export function captureDialogFocusReturn(): DialogFocusReturn {
  if (typeof document === 'undefined') return dialogFocusReturn(null)
  const active = document.activeElement as (DialogFocusTarget & { tagName?: string }) | null
  if (!active || active === (document.body as unknown as DialogFocusTarget) || active.tagName === 'BODY') {
    return dialogFocusReturn(null)
  }
  return dialogFocusReturn(active)
}
