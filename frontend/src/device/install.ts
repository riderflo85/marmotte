/*
 * The offer to install the app that some browsers make (Chrome and the browsers built on it, on Android and on a PC):
 * the event `beforeinstallprompt` is fired once the app can be installed, and the page may keep it to ask the parent
 * at the right moment. Safari and Firefox never fire it: on iPhone and iPad the guide of the first launch tells the
 * steps. The offer is fired soon after the page loads, before or after the screen that uses it is shown: `main.tsx`
 * captures it at launch, and the screen reads it here.
 */

/**
 * The event of the offer to install. It is not in the types of TypeScript (the event is not standard): only what the
 * app uses is described.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/BeforeInstallPromptEvent
 */
interface BeforeInstallPromptEvent extends Event {
  /** Shows the prompt of the browser. It can be called once per event. */
  prompt(): Promise<void>;
  /** What the parent chose in the prompt. */
  userChoice: Promise<{ outcome: "accepted" | "dismissed"; platform: string }>;
}

/** Whether `event` is an offer of the browser: it carries the `prompt()` that shows the prompt. */
function isInstallOffer(event: Event): event is BeforeInstallPromptEvent {
  return "prompt" in event && typeof event.prompt === "function" && "userChoice" in event;
}

/** The offer of the browser that waits for the parent, or `null`. */
let offer: BeforeInstallPromptEvent | null = null;

/** The parties to tell when the offer comes or goes: the screens that show the "Installer" button. */
const listeners = new Set<() => void>();

function notify(): void {
  for (const listener of [...listeners]) {
    listener();
  }
}

/**
 * Keeps the offer of the browser to install the app, for the screen of the first launch. Call it once at launch, as
 * early as possible: the offer comes only once. `preventDefault()` holds back the mini banner that the browser would
 * show by itself. The offer is forgotten when the app gets installed (by this prompt or from the menu of the browser).
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Window/beforeinstallprompt_event
 * https://developer.mozilla.org/en-US/docs/Web/API/Window/appinstalled_event
 */
export function captureInstallPrompt(target: EventTarget = window): void {
  target.addEventListener("beforeinstallprompt", (event) => {
    if (!isInstallOffer(event)) {
      return;
    }
    event.preventDefault();
    offer = event;
    notify();
  });
  target.addEventListener("appinstalled", () => {
    offer = null;
    notify();
  });
}

/** Whether the browser offered the installation and the parent can be asked now. */
export function canPromptInstall(): boolean {
  return offer !== null;
}

/**
 * Asks the parent to install the app: must be called from a tap (the browser refuses the prompt otherwise). Gives
 * `true` when the parent accepted, `false` when they dismissed it, when there was no offer, or when the browser
 * refused to show it. An offer is used once: a dismissed prompt makes the browser fire a new offer later.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/BeforeInstallPromptEvent/prompt
 * https://developer.mozilla.org/en-US/docs/Web/API/BeforeInstallPromptEvent/userChoice
 */
export async function promptInstall(): Promise<boolean> {
  const current = offer;
  if (current === null) {
    return false;
  }
  offer = null;
  notify();
  try {
    await current.prompt();
    return (await current.userChoice).outcome === "accepted";
  } catch (error) {
    console.warn("The browser did not show the prompt to install the app.", error);
    return false;
  }
}

/** Calls `listener` each time the offer comes or goes; gives the function that stops it. */
export function subscribeToInstallPrompt(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
