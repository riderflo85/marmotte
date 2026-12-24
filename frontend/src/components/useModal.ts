import { type RefObject, useLayoutEffect } from "react";

/**
 * Opens the `<dialog>` of `ref` as a modal window while the component is mounted: the browser keeps the focus inside it,
 * makes the rest of the page inert and gives the Escape key, which fires `cancel`. When it goes away, the focus goes back
 * to the element that had it when it opened (if it is still on the page): only `close()` gives it back by itself, and the
 * window is closed by unmounting.
 *
 * A layout effect: the window is open before any effect of its content gives it the focus. In development React runs it
 * twice: an open dialog is left as it is.
 *
 * https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/dialog
 * https://developer.mozilla.org/en-US/docs/Web/API/HTMLDialogElement/showModal
 * https://developer.mozilla.org/en-US/docs/Web/API/HTMLElement/focus
 * https://react.dev/reference/react/useLayoutEffect
 */
export function useModal(ref: RefObject<HTMLDialogElement | null>): void {
  useLayoutEffect(() => {
    const dialog = ref.current;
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
  }, [ref]);
}
