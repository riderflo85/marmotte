import { useEffect, useId, useRef } from "react";

import styles from "./ConfirmDialog.module.css";

type ConfirmDialogProps = {
  /** The question, as the title of the window ("Terminer la sieste ?"). */
  title: string;
  /** What the answer costs, under the title, if there is something to say. */
  message?: string;
  /** What the button that goes through says ("Terminer"). */
  confirmLabel: string;
  /** The parent goes through. */
  onConfirm: () => void;
  /** The parent gives up: the button "Annuler", the Escape key. */
  onCancel: () => void;
};

/**
 * A question that must be answered before something that cannot be undone: a modal window with "Annuler" (the safe
 * answer, first in the window, so that the browser focuses it when it opens the window) and the button that goes
 * through. It is shown as long as it is mounted: the screen that asks mounts it when the parent presses the button, and
 * unmounts it on either answer.
 *
 * It is the native `<dialog>` element, opened with `showModal()`: the browser keeps the focus inside it, makes the rest
 * of the page inert and gives the Escape key, which fires `cancel`. When it goes away, the focus goes back to the
 * element that had it when it opened (the button that asked): only `close()` gives it back by itself, and the window is
 * closed by unmounting.
 *
 * https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/dialog
 * https://developer.mozilla.org/en-US/docs/Web/API/HTMLDialogElement/showModal
 * https://developer.mozilla.org/en-US/docs/Web/API/HTMLDialogElement/cancel_event
 * https://developer.mozilla.org/en-US/docs/Web/API/HTMLElement/focus
 */
export function ConfirmDialog({ title, message, confirmLabel, onConfirm, onCancel }: ConfirmDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const messageId = useId();

  // Opened once mounted, closed when it goes away. In development React runs the effect twice: an open dialog is left
  // as it is. The element that has the focus is noted before the window takes it, and has it back at the end (if it is
  // still on the page: the action that the window asked for may have removed it).
  // https://react.dev/reference/react/useEffect
  useEffect(() => {
    const dialog = dialogRef.current;
    if (dialog === null) {
      return;
    }
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    if (!dialog.open) {
      dialog.showModal();
    }
    return () => {
      if (dialog.open) {
        dialog.close();
      }
      if (opener?.isConnected) {
        opener.focus();
      }
    };
  }, []);

  return (
    <dialog
      ref={dialogRef}
      className={styles.dialog}
      aria-labelledby={titleId}
      aria-describedby={message === undefined ? undefined : messageId}
      onCancel={(event) => {
        // The screen closes the window by unmounting it: the browser must not close it on its own as well.
        event.preventDefault();
        onCancel();
      }}
    >
      <h2 id={titleId} className={styles.title}>
        {title}
      </h2>
      {message !== undefined && (
        <p id={messageId} className={styles.message}>
          {message}
        </p>
      )}
      <div className={styles.actions}>
        <button type="button" className={styles.cancel} onClick={onCancel}>
          Annuler
        </button>
        <button type="button" className={styles.confirm} onClick={onConfirm}>
          {confirmLabel}
        </button>
      </div>
    </dialog>
  );
}
