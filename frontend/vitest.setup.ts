import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Vitest runs without globals: Testing Library cannot register its automatic cleanup,
// so each test would otherwise start with the elements rendered by the previous ones.
afterEach(() => {
  cleanup();
});

// jsdom does not implement `scrollTo` and prints an error when it is called: the router calls it after each navigation.
// https://developer.mozilla.org/en-US/docs/Web/API/Window/scrollTo
window.scrollTo = () => {};

// jsdom does not implement `showModal` and `close` of the `<dialog>` element: a modal window is made open as the
// browser does, with the `open` attribute (the focus trap and the Escape key are the browser's, not tested here).
// https://developer.mozilla.org/en-US/docs/Web/API/HTMLDialogElement/showModal
// https://developer.mozilla.org/en-US/docs/Web/API/HTMLDialogElement/close
if (typeof HTMLDialogElement.prototype.showModal !== "function") {
  HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement): void {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function close(this: HTMLDialogElement): void {
    this.removeAttribute("open");
    this.dispatchEvent(new Event("close"));
  };
}
