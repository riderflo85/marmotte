import { type ReactNode, useRef } from "react";

import dialogStyles from "../ConfirmDialog.module.css";
import { useModal } from "../useModal.ts";
import styles from "./Nest.module.css";

type NestDialogProps = {
  /** The id of the title of the window. */
  labelledBy: string;
  /** The Escape key, or the browser closing the window by itself. Nothing is done while `locked`. */
  onClose: () => void;
  /** A request is being sent: its answer must not be lost. */
  locked: boolean;
  children: ReactNode;
};

/** A modal window of the nest, shown as long as it is mounted. */
export function NestDialog({ labelledBy, onClose, locked, children }: NestDialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  useModal(ref);
  return (
    <dialog
      ref={ref}
      className={`${dialogStyles.dialog} ${styles.dialog}`}
      aria-labelledby={labelledBy}
      // https://developer.mozilla.org/en-US/docs/Web/API/HTMLDialogElement/cancel_event
      onCancel={(event) => {
        event.preventDefault();
        if (!locked) {
          onClose();
        }
      }}
      // Chrome lets a second Escape close the window whatever `cancel` said: it opens again, or it goes for good.
      // https://developer.mozilla.org/en-US/docs/Web/API/HTMLDialogElement/close_event
      onClose={() => {
        const dialog = ref.current;
        // The event comes late: the window may be open again (effects run twice in development), or gone.
        if (dialog === null || dialog.open) {
          return;
        }
        if (locked) {
          dialog.showModal();
        } else {
          onClose();
        }
      }}
    >
      {children}
    </dialog>
  );
}
