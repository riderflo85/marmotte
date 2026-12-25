import { useId, useRef } from "react";

import styles from "./ConfirmDialog.module.css";
import { useModal } from "./useModal.ts";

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
 * It is the native `<dialog>` element, opened as a modal window by `useModal`; the Escape key fires `cancel`.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/HTMLDialogElement/cancel_event
 */
export function ConfirmDialog({ title, message, confirmLabel, onConfirm, onCancel }: ConfirmDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const messageId = useId();

  useModal(dialogRef);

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
