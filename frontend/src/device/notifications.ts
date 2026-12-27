/*
 * The notifications of this device: whether the browser can receive them, and how to switch them on. Switching on is
 * the permission of the parent, the subscription of the browser to its push service with the key of the babyphone, and
 * the registration of that subscription at the babyphone, which then knows how to reach this device.
 *
 * Every call to the browser goes through `PushEnv`, so that a test gives its own (the real ones are `defaultPushEnv`).
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Push_API
 * https://developer.mozilla.org/en-US/docs/Web/API/Notifications_API
 */
import type { QueryClient } from "@tanstack/react-query";

import { isUnreachable, REQUEST_TIMEOUT_MS } from "../api/client.ts";
import { registerSubscription } from "../api/generated";
import { getVapidKeyOptions } from "../api/generated/@tanstack/react-query.gen";
import { queryClient } from "../services.ts";
import { isSubscribed, setSubscribed } from "./identity.ts";
import { notifyNotificationsChanged } from "./notificationsChange.ts";
import type { Platform } from "./platform.ts";
import { deviceStorage } from "./storage.ts";

/**
 * What the app uses of `Notification`: the permission of the parent, and the request for it.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Notification/permission_static
 * https://developer.mozilla.org/en-US/docs/Web/API/Notification/requestPermission_static
 */
export type NotificationApi = {
  readonly permission: NotificationPermission;
  requestPermission(): Promise<NotificationPermission>;
};

/**
 * What the app uses of a push subscription: its address and keys (`toJSON`), the key of the server it was made with
 * (`options`) and the way to end it.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/PushSubscription
 */
export type PushSubscriptionLike = {
  toJSON(): { endpoint?: string; keys?: Record<string, string> };
  readonly options: { readonly applicationServerKey: ArrayBuffer | null };
  unsubscribe(): Promise<boolean>;
};

/**
 * What the app uses of `PushManager`: the current subscription, and a new one.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/PushManager/getSubscription
 * https://developer.mozilla.org/en-US/docs/Web/API/PushManager/subscribe
 */
export type PushManagerLike = {
  getSubscription(): Promise<PushSubscriptionLike | null>;
  subscribe(options: {
    userVisibleOnly: boolean;
    applicationServerKey: Uint8Array<ArrayBuffer>;
  }): Promise<PushSubscriptionLike>;
};

/**
 * What the app uses of the service worker container: the registration once the worker is active.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerContainer/ready
 */
export type ServiceWorkerLike = {
  readonly ready: Promise<{ pushManager: PushManagerLike }>;
};

/** What the notifications of this device use of the outside: the browser, the cache of the answers, the storage. */
export type PushEnv = {
  /** `Notification` of the page, or `undefined` where the browser has none. */
  notification: NotificationApi | undefined;
  /** Whether the browser has a `PushManager` (an iPhone in a tab of Safari, and old browsers, have none). */
  hasPushManager: boolean;
  /** `navigator.serviceWorker`, or `undefined` where the browser has none (or refuses it: insecure address). */
  serviceWorker: ServiceWorkerLike | undefined;
  /** The cache of the answers, which fetches the key of the babyphone. */
  queryClient: QueryClient;
  /** The storage of the device (`deviceStorage()`), or `null` where the browser refuses it. */
  storage: Storage | null;
};

/** What the page really has, read now: the globals of the browser, the cache of the app and its storage. */
export function defaultPushEnv(): PushEnv {
  return {
    notification: typeof Notification === "undefined" ? undefined : Notification,
    hasPushManager: "PushManager" in window,
    serviceWorker: "serviceWorker" in navigator ? navigator.serviceWorker : undefined,
    queryClient,
    storage: deviceStorage(),
  };
}

/**
 * Whether this device can receive the notifications:
 * - `needs-install`: an iPhone or an iPad where the app is not installed (Safari has no Web Push in a tab);
 * - `unsupported`: the browser lacks `Notification`, `PushManager` or the service worker;
 * - `supported`: it has them all.
 */
export type PushSupport = "supported" | "needs-install" | "unsupported";

/** Tells whether this device can receive the notifications (`PushSupport`). */
export function pushSupport(platform: Platform, env: PushEnv = defaultPushEnv()): PushSupport {
  if (platform.iosNotInstalled) {
    return "needs-install";
  }
  if (env.notification === undefined || !env.hasPushManager || env.serviceWorker === undefined) {
    return "unsupported";
  }
  return "supported";
}

/**
 * Whether the notifications are on for this device: the parent allowed them and the babyphone registered its
 * subscription. Anything else is a device that the babyphone cannot reach.
 */
export function notificationsEnabled(env: PushEnv = defaultPushEnv()): boolean {
  return env.notification?.permission === "granted" && env.storage !== null && isSubscribed(env.storage);
}

/**
 * Decodes a key in base64url (the form in which the API gives the key of the babyphone) into the bytes that
 * `applicationServerKey` wants.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Window/atob
 * https://developer.mozilla.org/en-US/docs/Web/API/PushManager/subscribe#applicationserverkey
 */
export function urlBase64ToUint8Array(value: string): Uint8Array<ArrayBuffer> {
  const padded = value + "=".repeat((4 - (value.length % 4)) % 4);
  const binary = atob(padded.replace(/-/g, "+").replace(/_/g, "/"));
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index);
  }
  return bytes;
}

/**
 * How long the browser has to subscribe, in milliseconds. Longer than a request to the babyphone: the browser asks its
 * push service, on the internet, and the first time can be slow. The answer of the parent to the prompt comes before,
 * and is not counted.
 */
export const SUBSCRIBE_TIMEOUT_MS = 20_000;

/**
 * The result of switching the notifications on:
 * - `denied`: the parent did not allow them (or closed the prompt), or the browser says the permission is not there;
 * - `unsupported`: the browser cannot subscribe (no Web Push, or its push service refuses or fails at once);
 * - `browser-silent`: the browser did not answer in time (no active service worker, push service out of reach);
 * - `refused-by-babyphone`: the babyphone answered 422: the push service or the keys of this browser are not usable;
 * - `babyphone-error`: the babyphone failed for another reason (a 5xx, a refusal, an answer that is not its own):
 *   nothing is wrong with the browser, trying again later may work;
 * - `unreachable`: the babyphone did not answer.
 */
export type EnableResult =
  | { ok: true }
  | {
      ok: false;
      reason: "denied" | "unsupported" | "browser-silent" | "refused-by-babyphone" | "babyphone-error" | "unreachable";
    };

type Failure = Extract<EnableResult, { ok: false }>;

const UNSUPPORTED: Failure = { ok: false, reason: "unsupported" };
const DENIED: Failure = { ok: false, reason: "denied" };
const BROWSER_SILENT: Failure = { ok: false, reason: "browser-silent" };

/** The status with which the babyphone refuses a subscription that this browser made (`HttpError(422)` of the back). */
const UNUSABLE_SUBSCRIPTION_STATUS = 422;

/**
 * What a failed call to the babyphone means. No answer (network, timeout, a 502 or a 504 of the proxy: `GatewayError`)
 * is `unreachable`. A 422 on the registration is the babyphone saying that this browser's subscription is no good
 * (`refused-by-babyphone`). Anything else, another 5xx (the database of the babyphone is locked), a refusal
 * (`ApiRefusal`), a page that is not the babyphone's, is a failure of the babyphone, not of the browser
 * (`babyphone-error`). `status` is that of the answer, when there was one and the call can tell it (the registration;
 * the key never answers 422).
 */
function failureOfRequest(error: unknown, status?: number): Failure {
  if (isUnreachable(error)) {
    return { ok: false, reason: "unreachable" };
  }
  return { ok: false, reason: status === UNUSABLE_SUBSCRIPTION_STATUS ? "refused-by-babyphone" : "babyphone-error" };
}

/**
 * What the browser answers, or `null` if it does not within `delayMs`: waiting for ever would hang the screen. The
 * browser is not stopped: its answer may still come.
 */
async function answerWithin<T>(answer: Promise<T>, delayMs: number): Promise<T | null> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<null>((resolve) => {
    timer = setTimeout(() => resolve(null), delayMs);
  });
  try {
    return await Promise.race([answer, timeout]);
  } finally {
    clearTimeout(timer);
  }
}

/** Whether `subscription` was made with the key `keyBytes`; one that does not tell its key is taken as matching. */
function madeWithKey(subscription: PushSubscriptionLike, keyBytes: Uint8Array): boolean {
  const current = subscription.options.applicationServerKey;
  if (current === null) {
    return true;
  }
  const bytes = new Uint8Array(current);
  return bytes.length === keyBytes.length && bytes.every((value, index) => value === keyBytes[index]);
}

/**
 * The subscription of the browser for the key `keyBytes`: the current one if it was made with that key, otherwise a
 * new one. `subscribe()` refuses to change the key of an existing subscription (the data of the babyphone may have
 * been wiped, which gives it a new key): the old one ends first.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/PushSubscription/unsubscribe
 */
async function subscriptionFor(
  pushManager: PushManagerLike,
  keyBytes: Uint8Array<ArrayBuffer>,
): Promise<PushSubscriptionLike> {
  const current = await pushManager.getSubscription();
  if (current !== null) {
    if (madeWithKey(current, keyBytes)) {
      return current;
    }
    await current.unsubscribe();
  }
  return pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes });
}

/**
 * The public key of the babyphone, in base64url. With `preferCached`, the one in the cache of the answers is used if
 * there is one, with no request; otherwise, or without `preferCached`, it is asked for.
 *
 * Why the cache: on iPhone the subscription must be asked within the gesture of the parent, and a network request
 * between the permission and `subscribe()` risks losing it (`docs/runbooks/tester-les-notifications-sur-iphone.md`). The
 * screen that offers "Activer" loads the key as it shows (`NotificationsPanel`), as the diagnostic page of lot 3
 * (`backend/marmotte/notifications/push_test/index.html`) did when it opened; the tap then finds it in the cache. A key
 * that could not be loaded is asked for here, as a fallback.
 *
 * `fetchQuery` always asks again (its `staleTime` is 0) and joins a load that is still on its way. `retry: false`: the
 * app's cache retries a failed query, which would keep "Activer" waiting for the delay of the retry on a babyphone that
 * does not answer; the parent is told at once and taps again.
 *
 * https://tanstack.com/query/latest/docs/framework/react/reference/QueryClient#queryclientgetquerydata
 * https://tanstack.com/query/latest/docs/framework/react/reference/QueryClient#queryclientfetchquery
 * https://tanstack.com/query/latest/docs/framework/react/guides/query-retries
 */
async function readPublicKey(env: PushEnv, preferCached: boolean): Promise<string> {
  const options = getVapidKeyOptions();
  const cached = preferCached ? env.queryClient.getQueryData(options.queryKey) : undefined;
  return (cached ?? (await env.queryClient.fetchQuery({ ...options, retry: false }))).public_key;
}

/**
 * Subscribes the browser and registers the subscription at the babyphone, once the permission is granted: the key of
 * the babyphone, the subscription and the registration, which the device remembers.
 * Never throws: what nobody planned for is logged for the developer and counts as a browser that cannot.
 */
async function subscribeAndRegister(
  env: PushEnv,
  serviceWorker: ServiceWorkerLike,
  preferCachedKey: boolean,
): Promise<EnableResult> {
  let result: EnableResult;
  try {
    result = await subscribeAndRegisterSteps(env, serviceWorker, preferCachedKey);
  } catch (error) {
    console.warn("The notifications of this device could not be set up.", error);
    return UNSUPPORTED;
  }
  if (result.ok) {
    // The subscription is registered: the screens that show whether the notifications are on (the reminder, the
    // list of the phones) read it again. Outside the `try`, so that what a screen does cannot undo the result.
    notifyNotificationsChanged();
  }
  return result;
}

/** The steps of `subscribeAndRegister`: each failure that is expected gives its `reason`, the others are thrown. */
async function subscribeAndRegisterSteps(
  env: PushEnv,
  serviceWorker: ServiceWorkerLike,
  preferCachedKey: boolean,
): Promise<EnableResult> {
  // A page without a worker (`npm run dev` has none) never gets it.
  // https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerContainer/ready
  const registration = await answerWithin(serviceWorker.ready, REQUEST_TIMEOUT_MS);
  if (registration === null) {
    return BROWSER_SILENT;
  }

  let keyBytes: Uint8Array<ArrayBuffer>;
  try {
    const public_key = await readPublicKey(env, preferCachedKey);
    keyBytes = urlBase64ToUint8Array(public_key);
  } catch (error) {
    return failureOfRequest(error);
  }

  const answer = subscriptionFor(registration.pushManager, keyBytes);
  let subscription: PushSubscriptionLike | null;
  try {
    subscription = await answerWithin(answer, SUBSCRIBE_TIMEOUT_MS);
  } catch (error) {
    // `NotAllowedError`: the permission is not there after all. Anything else: the push service cannot be reached
    // (Brave without the Google services for push messages, a network that blocks it…).
    return error instanceof DOMException && error.name === "NotAllowedError" ? DENIED : UNSUPPORTED;
  }
  if (subscription === null) {
    // It may still come, and replace the one that a later try registered: the babyphone must have the one that the
    // browser holds, or the alerts go nowhere. A late refusal changes nothing.
    void answer.then(
      () => resendSubscription(env),
      () => {},
    );
    return BROWSER_SILENT;
  }

  // The keys go exactly as `toJSON()` gives them (base64url): the API refuses the standard base64.
  const { endpoint, keys } = subscription.toJSON();
  if (!endpoint || !keys?.p256dh || !keys.auth) {
    return UNSUPPORTED;
  }
  // Not `throwOnError`: the status of the answer is needed (a 422 is the browser's fault, the rest is the babyphone's).
  // A call that fails gives `error`, and `response` only when the babyphone answered.
  const { data, error, response } = await registerSubscription({
    body: { endpoint, keys: { p256dh: keys.p256dh, auth: keys.auth } },
  });
  if (error !== undefined) {
    return failureOfRequest(error, response?.status);
  }
  // A server that is not the babyphone (the page of the app behind a proxy) may answer 200 with something else.
  if (typeof data?.phone_id !== "number") {
    return { ok: false, reason: "babyphone-error" };
  }
  if (env.storage !== null) {
    setSubscribed(env.storage);
  }
  return { ok: true };
}

/**
 * Switches the notifications on for this device: asks the parent, subscribes the browser with the
 * key of the babyphone, registers the subscription there, and remembers it.
 *
 * Call it from the tap of the parent and do not `await` anything before: the permission is asked on the very first
 * line, because iOS only accepts it inside the gesture. The chain after it is the permission, `serviceWorker.ready`,
 * and `subscribe()`, with no request in between when the screen keeps the key in the cache of the answers (the panel
 * that offers "Activer" watches it with `useQuery`); the key is asked for here only when the cache has none. Never
 * throws; a failure is a `reason`.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Notification/requestPermission_static
 * https://developer.mozilla.org/en-US/docs/Web/API/User_activation
 */
export async function enableNotifications(env: PushEnv = defaultPushEnv()): Promise<EnableResult> {
  const { notification, serviceWorker } = env;
  if (notification === undefined || !env.hasPushManager || serviceWorker === undefined) {
    return UNSUPPORTED;
  }
  let permission: NotificationPermission;
  try {
    permission = await notification.requestPermission();
  } catch {
    return UNSUPPORTED;
  }
  if (permission !== "granted") {
    return DENIED;
  }
  // In the tap: the key preloaded by the screen is used if it is there, so that no request lies between the permission
  // and `subscribe()`.
  return subscribeAndRegister(env, serviceWorker, true);
}

/**
 * What `resendSubscription` came to:
 * - `sent`: the babyphone has the current subscription;
 * - `skipped`: nothing was sent, because the notifications are not on (the permission is not granted, or the browser has
 *   no Web Push);
 * - `failed`: it tried and could not (the babyphone did not answer or refused, the browser could not subscribe, or not
 *   in time: its subscription may still be sent later).
 */
export type ResendOutcome = "sent" | "skipped" | "failed";

/**
 * Sends the subscription of this device to the babyphone again, silently: at each opening of the app, because a push
 * service may end a subscription without telling (Apple does not always say), and the babyphone must have the current
 * one; and when the browser subscribes after the delay (`SUBSCRIBE_TIMEOUT_MS`). Only when the parent already allowed
 * the notifications: it never asks, never shows anything, never throws, and says what happened (`ResendOutcome`).
 *
 * The current subscription goes, or a new one if the browser lost its own (or made it with another key).
 */
export async function resendSubscription(env: PushEnv = defaultPushEnv()): Promise<ResendOutcome> {
  const { notification, serviceWorker } = env;
  if (notification?.permission !== "granted" || !env.hasPushManager || serviceWorker === undefined) {
    return "skipped";
  }
  // Nobody is tapping: the key is asked for again, the babyphone may have changed it since it was preloaded.
  const result = await subscribeAndRegister(env, serviceWorker, false);
  return result.ok ? "sent" : "failed";
}
