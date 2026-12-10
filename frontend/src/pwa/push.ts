/*
 * What the service worker (`src/sw.ts`) does with a push and with a tap on a notification, without the types of the
 * worker (`ServiceWorkerGlobalScope`): the worker gives it what it needs, and the tests give it fakes.
 */

/** Value of the `web_push` key that marks a declarative message (RFC 8030): the babyphone's own format. */
const DECLARATIVE_WEB_PUSH = 8030;

/** Title of the notification shown when a push cannot be read: a push that shows nothing is penalised by the browser. */
const FALLBACK_TITLE = "Marmotte";

/** Where a tap goes when the notification does not say, or says something unusable: the app. */
const FALLBACK_NAVIGATE = "/";

/**
 * The paths the back serves itself and never answers with the app: the API, the two test pages and the admin.
 *
 * The service worker does not answer these with `index.html` (a navigation to one of them goes to the network), and a
 * window open on one of them is not a window of the app.
 *
 * https://developer.chrome.com/docs/workbox/modules/workbox-routing#how_to_register_a_navigation_route
 */
export const NON_APP_PATHS: RegExp[] = [/^\/api\//, /^\/push-test\//, /^\/live-test\//, /^\/admin\//];

/** What to show for a push: the title and the options of `showNotification()`. */
export interface PushNotification {
  title: string;
  options: NotificationOptions;
}

/** A window of the browser, as `Clients.matchAll()` gives it: only what `openNotificationTarget` uses. */
export interface WindowClientLike {
  url: string;
  focus(): Promise<unknown>;
  navigate(url: string): Promise<unknown>;
}

/** The `clients` of the service worker: only what `openNotificationTarget` uses. */
export interface WindowClientsLike {
  matchAll(options: { type: "window"; includeUncontrolled: boolean }): Promise<readonly WindowClientLike[]>;
  openWindow(url: string): Promise<unknown>;
}

/** A value that is a non-empty text, or `undefined`. */
function textOrUndefined(value: unknown): string | undefined {
  return typeof value === "string" && value !== "" ? value : undefined;
}

/**
 * Turns the content of a push into the notification to show.
 *
 * The babyphone sends the declarative format, `{"web_push": 8030, "notification": {title, body, lang, navigate, tag}}`
 * (`docs/features/notifications.md`): the title, the body, the language and the tag are kept, and the address to open
 * goes in `data.navigate`, for `notificationclick`. A content that is missing, not JSON or not of this form still gives
 * a notification, "Marmotte", which opens the app.
 *
 * `text` is `event.data.text()`, or `null` when the push has no content.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/PushMessageData/text
 * https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerRegistration/showNotification
 */
export function parsePushPayload(text: string | null): PushNotification {
  const fallback: PushNotification = { title: FALLBACK_TITLE, options: { data: { navigate: FALLBACK_NAVIGATE } } };
  if (text === null) {
    return fallback;
  }
  let message: unknown;
  try {
    message = JSON.parse(text);
  } catch {
    return fallback;
  }
  if (typeof message !== "object" || message === null) {
    return fallback;
  }
  const { web_push: marker, notification } = message as { web_push?: unknown; notification?: unknown };
  if (marker !== DECLARATIVE_WEB_PUSH || typeof notification !== "object" || notification === null) {
    return fallback;
  }
  const fields = notification as Record<string, unknown>;
  const title = textOrUndefined(fields.title);
  if (title === undefined) {
    return fallback;
  }
  const options: NotificationOptions = { data: { navigate: textOrUndefined(fields.navigate) ?? FALLBACK_NAVIGATE } };
  const body = textOrUndefined(fields.body);
  const lang = textOrUndefined(fields.lang);
  const tag = textOrUndefined(fields.tag);
  if (body !== undefined) options.body = body;
  if (lang !== undefined) options.lang = lang;
  if (tag !== undefined) options.tag = tag;
  return { title, options };
}

/**
 * The address to open for a tap, from `event.notification.data`: the `navigate` that `parsePushPayload` stored, or the
 * app.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Notification/data
 */
export function navigateOf(data: unknown): string {
  if (typeof data === "object" && data !== null && "navigate" in data) {
    return textOrUndefined(data.navigate) ?? FALLBACK_NAVIGATE;
  }
  return FALLBACK_NAVIGATE;
}

/**
 * The address to open, whole: `navigate` read on `origin`, or the root of the app when it leads to another origin.
 * A notification never takes the phone to another site, whatever its content says.
 */
function targetUrl(navigate: string, origin: string): string {
  try {
    const url = new URL(navigate, origin);
    if (url.origin === origin) {
      return url.href;
    }
  } catch {
    // Not an address: the app is opened instead.
  }
  return new URL(FALLBACK_NAVIGATE, origin).href;
}

/** Whether `url` is a page of the app: on its origin, and not one of the paths the back serves itself. */
function isAppWindow(url: string, origin: string): boolean {
  try {
    const { origin: windowOrigin, pathname } = new URL(url);
    return windowOrigin === origin && !NON_APP_PATHS.some((pattern) => pattern.test(pathname));
  } catch {
    return false;
  }
}

/**
 * Opens what a notification points to, when it is touched.
 *
 * A window of the app that is already open comes to the front and goes to the address; without one, a new window
 * opens on it. `navigate` is an address, whole or only a path; one on another origin than `origin` (the one of the
 * service worker) becomes `/`.
 *
 * When the address is the root of the app (the test notification, which only says that it works), an open window is
 * put in front and not navigated: `navigate()` loads the page again, which would send a parent who is in the first
 * launch back to its first step, and anyone else back to the opening of the app. The alerts point to the live, and keep
 * the navigation.
 *
 * Only the windows that this worker controls are looked at: `WindowClient.navigate()` refuses the others. `focus()`
 * is allowed only while the tap is handled, and uses up the permission that `openWindow()` needs, so it goes first:
 * the navigation can take longer than the permission lasts. A `focus()` that is refused does not stop the navigation.
 * When the navigation itself is refused, a window opens instead (the permission may be gone: the call is then
 * rejected, and the window put in front is what remains).
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Clients/matchAll
 * https://developer.mozilla.org/en-US/docs/Web/API/Clients/openWindow
 * https://developer.mozilla.org/en-US/docs/Web/API/WindowClient/focus
 * https://developer.mozilla.org/en-US/docs/Web/API/WindowClient/navigate
 */
export async function openNotificationTarget(
  clients: WindowClientsLike,
  navigate: string,
  origin: string,
): Promise<void> {
  const url = targetUrl(navigate, origin);
  const windows = await clients.matchAll({ type: "window", includeUncontrolled: false });
  const appWindow = windows.find((candidate) => isAppWindow(candidate.url, origin));
  if (appWindow === undefined) {
    await clients.openWindow(url);
    return;
  }
  try {
    await appWindow.focus();
  } catch {
    // No tap to use: the window stays where it is, and the rest goes on (the navigation, unless the target is `/`).
  }
  if (url === new URL(FALLBACK_NAVIGATE, origin).href) {
    return;
  }
  try {
    await appWindow.navigate(url);
  } catch {
    await clients.openWindow(url);
  }
}
