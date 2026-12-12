import { onTestFinished } from "vitest";

/** A page of a test: a document of its own, whose visibility the test sets. */
export type FakePage = {
  /** The document to give to what watches the page: it reports the visibility the test set, and fires the event. */
  doc: Document;
  /** The page comes to the front: `visibilityState` becomes `"visible"` and `visibilitychange` fires. */
  show(): void;
  /** The page goes to the background: `visibilityState` becomes `"hidden"` and `visibilitychange` fires. */
  hide(): void;
};

/**
 * A page for the tests, visible at first. It is a document of its own (`document.implementation.createHTMLDocument`), so
 * the document of jsdom is left as it is.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilityState
 * https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilitychange_event
 */
export function fakePage(): FakePage {
  const doc = document.implementation.createHTMLDocument("test");
  let visibility: DocumentVisibilityState = "visible";
  Object.defineProperty(doc, "visibilityState", { configurable: true, get: () => visibility });
  const change = (next: DocumentVisibilityState): void => {
    visibility = next;
    doc.dispatchEvent(new Event("visibilitychange"));
  };
  return { doc, show: () => change("visible"), hide: () => change("hidden") };
}

/**
 * Makes the document of the test (`document`, the one the app code reads) report the visibility the test sets, for the
 * rest of the current test: it is visible at first, `hide()` and `show()` change it and fire `visibilitychange`. Call
 * it inside the test, before the app renders. For what takes its page as a parameter, `fakePage` leaves jsdom alone.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilityState
 * https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilitychange_event
 */
export function stubDocumentVisibility(): Pick<FakePage, "show" | "hide"> {
  let visibility: DocumentVisibilityState = "visible";
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visibility });
  onTestFinished(() => {
    // Back to the getter of jsdom, which sits on the prototype of the document.
    Reflect.deleteProperty(document, "visibilityState");
  });
  const change = (next: DocumentVisibilityState): void => {
    visibility = next;
    document.dispatchEvent(new Event("visibilitychange"));
  };
  return { show: () => change("visible"), hide: () => change("hidden") };
}
