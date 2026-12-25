import { QueryClient } from "@tanstack/react-query";
import { onTestFinished, vi } from "vitest";

import { makeNest } from "./stateFixture.ts";
import type { PushEnv, PushSubscriptionLike } from "../device/notifications.ts";

/** The public key of the babyphone as the API gives it (base64url) and its bytes: `urlBase64ToUint8Array` of the first. */
export const VAPID_KEY = "AQIDBA";
export const VAPID_KEY_BYTES = new Uint8Array([1, 2, 3, 4]);

/**
 * The routes of a fake API for a babyphone that knows its key and knows and registers this device as the phone `phoneId`
 * (`useFakeApi`): the key, the registration and the test notification (sent to `recipients` phones).
 */
export function pushRoutes(phoneId = 7, recipients = 1) {
  return {
    "GET /api/nest": { body: makeNest({ phone_id: phoneId }) },
    "GET /api/notifications/vapid-key": { body: { public_key: VAPID_KEY } },
    "POST /api/notifications/subscriptions": { status: 201, body: { phone_id: phoneId, receives_alerts: true } },
    "POST /api/notifications/test": { body: { notification_id: "n-1", recipients } },
  };
}

/** A subscription as the browser gives it: the address of the push service and the two keys of `toJSON()`. */
export function fakeSubscription(
  options: { endpoint?: string; keyBytes?: Uint8Array | null } = {},
): PushSubscriptionLike & { unsubscribe: ReturnType<typeof vi.fn<() => Promise<boolean>>> } {
  const { endpoint = "https://push.example/abc", keyBytes = VAPID_KEY_BYTES } = options;
  return {
    toJSON: () => ({ endpoint, keys: { p256dh: "P256DH-KEY", auth: "AUTH-KEY" } }),
    options: { applicationServerKey: keyBytes === null ? null : (keyBytes.slice().buffer as ArrayBuffer) },
    unsubscribe: vi.fn<() => Promise<boolean>>().mockResolvedValue(true),
  };
}

/** What `makeFakePush` lets a test choose. */
export type FakePushOptions = {
  /** What the browser says before the parent is asked (`default` by default). */
  permission?: NotificationPermission;
  /** What the parent answers when asked (`granted` by default). */
  answer?: NotificationPermission;
  /** The subscription the browser already has, or `null` (the default). */
  existing?: PushSubscriptionLike | null;
  /** What `subscribe()` does: gives the subscription (the default), or rejects. */
  subscribeError?: unknown;
  /** What the service worker does: `ready` resolves at once (`true`, the default) or never (`false`). */
  workerReady?: boolean;
  /** `false`: the browser has no `Notification`, `PushManager` or service worker at all. */
  supported?: boolean;
};

/**
 * A browser that can do Web Push, with fakes the test reads: `Notification` (with `requestPermission`), a service worker
 * whose `pushManager` has `getSubscription` and `subscribe`, and an in-memory cache of answers (no retry). The storage is
 * the real `localStorage` of jsdom, emptied now and at the end of the test.
 *
 * Like a browser, `requestPermission` changes `Notification.permission` to the answer of the parent.
 */
export function makeFakePush(options: FakePushOptions = {}) {
  const { permission = "default", answer = "granted", existing = null, subscribeError, workerReady = true } = options;
  const notification = {
    permission,
    requestPermission: vi.fn(async (): Promise<NotificationPermission> => {
      notification.permission = answer;
      return answer;
    }),
  };
  const created = fakeSubscription();
  const getSubscription = vi.fn<() => Promise<PushSubscriptionLike | null>>().mockResolvedValue(existing);
  const subscribe =
    vi.fn<(options: { userVisibleOnly: boolean; applicationServerKey: Uint8Array }) => Promise<PushSubscriptionLike>>();
  if (subscribeError === undefined) {
    subscribe.mockResolvedValue(created);
  } else {
    subscribe.mockRejectedValue(subscribeError);
  }
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  localStorage.clear();
  onTestFinished(() => {
    localStorage.clear();
    queryClient.clear();
  });
  const env: PushEnv =
    options.supported === false
      ? { notification: undefined, hasPushManager: false, serviceWorker: undefined, queryClient, storage: localStorage }
      : {
          notification,
          hasPushManager: true,
          serviceWorker: {
            ready: workerReady
              ? Promise.resolve({ pushManager: { getSubscription, subscribe } })
              : new Promise(() => {}),
          },
          queryClient,
          storage: localStorage,
        };
  return { env, notification, getSubscription, subscribe, created, queryClient };
}
