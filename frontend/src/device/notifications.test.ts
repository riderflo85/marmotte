import { afterEach, describe, expect, it, vi } from "vitest";

import { REQUEST_TIMEOUT_MS } from "../api/client.ts";
import { getVapidKeyOptions } from "../api/generated/@tanstack/react-query.gen";
import { fakeSubscription, makeFakePush, pushRoutes, VAPID_KEY, VAPID_KEY_BYTES } from "../test/fakePush.ts";
import { type FakeRoute, useFakeApi } from "../test/fakeApi.ts";
import { getPhoneId, setPhoneId } from "./identity.ts";
import {
  enableNotifications,
  notificationsEnabled,
  type PushEnv,
  pushSupport,
  resendSubscription,
  urlBase64ToUint8Array,
} from "./notifications.ts";
import { subscribeToNotificationsChange } from "./notificationsChange.ts";
import type { Platform } from "./platform.ts";

const DESKTOP: Platform = { kind: "desktop", installed: false, iosNotInstalled: false };
const IPHONE_IN_SAFARI: Platform = { kind: "iphone", installed: false, iosNotInstalled: true };
const IPHONE_INSTALLED: Platform = { kind: "iphone", installed: true, iosNotInstalled: false };

/** The body of what the page sent to a route, read from the requests the fake API recorded. */
function recordingRoute(requests: Request[], body: unknown, status = 200): (request: Request) => Promise<Response> {
  return async (request) => {
    requests.push(request.clone());
    return Response.json(body, { status });
  };
}

/** What a screen that offers "Activer" does as it shows: the key of the babyphone goes into the cache of the answers. */
async function preloadKey(env: PushEnv): Promise<void> {
  await env.queryClient.prefetchQuery(getVapidKeyOptions());
}

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("urlBase64ToUint8Array", () => {
  it("decodes the base64url of the key, with or without padding", () => {
    // GIVEN the key of the babyphone, in base64url (no padding)
    // WHEN it is decoded
    // THEN the bytes come back
    expect(urlBase64ToUint8Array("AQIDBA")).toEqual(VAPID_KEY_BYTES);
    expect(urlBase64ToUint8Array("AQIDBA==")).toEqual(VAPID_KEY_BYTES);
  });

  it("reads the characters of base64url that base64 writes otherwise", () => {
    // GIVEN bytes whose base64 has `+` and `/`, written in base64url with `-` and `_`
    // WHEN they are decoded
    // THEN they are the right bytes
    expect(urlBase64ToUint8Array("-_--")).toEqual(new Uint8Array([251, 255, 190]));
  });
});

describe("pushSupport", () => {
  it("iPhone and iPad in Safari without installation need the installation first", () => {
    // GIVEN a browser that has everything, on an iPhone not installed
    const { env } = makeFakePush();

    // WHEN the support is asked for
    // THEN the installation comes first (Safari has no push in a tab, whatever `env` says)
    expect(pushSupport(IPHONE_IN_SAFARI, env)).toBe("needs-install");
  });

  it("an installed iPhone, and any other device that has everything, is supported", () => {
    // GIVEN a browser that has Notification, PushManager and a service worker
    const { env } = makeFakePush();

    // WHEN the support is asked for
    // THEN it is supported
    expect(pushSupport(IPHONE_INSTALLED, env)).toBe("supported");
    expect(pushSupport(DESKTOP, env)).toBe("supported");
  });

  it.each([
    ["Notification", { notification: undefined }],
    ["PushManager", { hasPushManager: false }],
    ["service worker", { serviceWorker: undefined }],
  ])("a browser without %s is not supported", (_name, missing) => {
    // GIVEN a browser that lacks one of the three
    const { env } = makeFakePush();

    // WHEN the support is asked for
    // THEN it is unsupported
    expect(pushSupport(DESKTOP, { ...env, ...missing })).toBe("unsupported");
  });
});

describe("notificationsEnabled", () => {
  it("needs the permission and a phone id", () => {
    // GIVEN a browser where the permission is granted
    const { env } = makeFakePush({ permission: "granted" });

    // WHEN the babyphone has not given an id yet
    // THEN the notifications are not enabled
    expect(notificationsEnabled(env)).toBe(false);

    // WHEN it has
    setPhoneId(localStorage, 4);

    // THEN they are
    expect(notificationsEnabled(env)).toBe(true);
  });

  it("is not enabled when the permission is not granted, whatever the id", () => {
    // GIVEN a phone id and a permission that is not granted
    const { env } = makeFakePush({ permission: "denied" });
    setPhoneId(localStorage, 4);

    // WHEN it is asked for
    // THEN the notifications are not enabled
    expect(notificationsEnabled(env)).toBe(false);
  });
});

describe("enableNotifications", () => {
  it("enables: asks, subscribes with the key, sends name, endpoint and keys, stores the phone id", async () => {
    // GIVEN a browser that can subscribe and a babyphone that registers it as the phone 7
    const requests: Request[] = [];
    useFakeApi({
      ...pushRoutes(),
      "POST /api/notifications/subscriptions": recordingRoute(requests, { phone_id: 7, receives_alerts: true }, 201),
    });
    const { env, notification, subscribe } = makeFakePush();

    // WHEN the notifications are enabled
    const result = await enableNotifications("Salon", env);

    // THEN the parent was asked, the browser subscribed with the key of the babyphone (as bytes)
    expect(notification.requestPermission).toHaveBeenCalledTimes(1);
    expect(subscribe).toHaveBeenCalledWith({ userVisibleOnly: true, applicationServerKey: VAPID_KEY_BYTES });
    // AND the babyphone received the name, the endpoint and the keys exactly as the browser gave them
    expect(requests).toHaveLength(1);
    expect(await requests[0].json()).toEqual({
      name: "Salon",
      endpoint: "https://push.example/abc",
      keys: { p256dh: "P256DH-KEY", auth: "AUTH-KEY" },
    });
    // AND the id it answered is kept by the device
    expect(result).toEqual({ ok: true, phoneId: 7 });
    expect(getPhoneId(localStorage)).toBe(7);
  });

  it("asks the permission before anything else, in the gesture", async () => {
    // GIVEN a browser that can subscribe
    useFakeApi(pushRoutes());
    const { env, notification } = makeFakePush();

    // WHEN the notifications are enabled, from the tap (nothing is awaited by the caller)
    const enabling = enableNotifications("Salon", env);

    // THEN the permission was already asked when the call returned: iOS only accepts it inside the gesture
    expect(notification.requestPermission).toHaveBeenCalledTimes(1);

    // AND the rest of the chain is let to end before the test does
    await enabling;
  });

  it("denied sends nothing", async () => {
    // GIVEN a parent who refuses (any request would fail the test: the fake API has no route)
    useFakeApi({});
    const { env, subscribe } = makeFakePush({ answer: "denied" });

    // WHEN the notifications are enabled
    const result = await enableNotifications("Salon", env);

    // THEN it is a refusal of the permission: nothing was subscribed, sent or kept
    expect(result).toEqual({ ok: false, reason: "denied" });
    expect(subscribe).not.toHaveBeenCalled();
    expect(getPhoneId(localStorage)).toBeNull();
  });

  it("a prompt closed without an answer counts as denied", async () => {
    // GIVEN a parent who closes the prompt: the permission stays `default`
    useFakeApi({});
    const { env } = makeFakePush({ answer: "default" });

    // WHEN the notifications are enabled
    // THEN nothing is subscribed, and the result is `denied`
    expect(await enableNotifications("Salon", env)).toEqual({ ok: false, reason: "denied" });
  });

  it.each([
    ["the validation of the API (`detail` is a list)", { detail: [{ msg: "unknown push service" }] }],
    [
      "the refusal of the back (`detail` is a sentence)",
      { detail: "The endpoint is not the address of a known push service." },
    ],
  ])("a 422 is refused by the babyphone: %s", async (_case, body) => {
    // GIVEN a babyphone that says the subscription cannot be used: the push service or the keys of this browser
    useFakeApi({ ...pushRoutes(), "POST /api/notifications/subscriptions": { status: 422, body } });
    const { env } = makeFakePush();

    // WHEN the notifications are enabled
    const result = await enableNotifications("Salon", env);

    // THEN the babyphone refused this browser, and the device keeps no id
    expect(result).toEqual({ ok: false, reason: "refused-by-babyphone" });
    expect(getPhoneId(localStorage)).toBeNull();
  });

  it.each<[string, FakeRoute]>([
    ["a 500 with no body", { status: 500 }],
    ["a 500 with a page of text", () => new Response("database is locked", { status: 500 })],
    ["a 409 refusal", { status: 409, body: { detail: "The babyphone is in maintenance.", code: "maintenance" } }],
    ["a 503 refusal", { status: 503, body: { detail: "Not ready.", code: "detection_starting" } }],
    ["a 404", { status: 404, body: { detail: "Not Found" } }],
  ])("a failure of the babyphone is not the fault of the browser: %s", async (_case, route) => {
    // GIVEN a babyphone that fails to register the subscription, for a reason that has nothing to do with the browser
    useFakeApi({ ...pushRoutes(), "POST /api/notifications/subscriptions": route });
    const { env } = makeFakePush();

    // WHEN the notifications are enabled
    const result = await enableNotifications("Salon", env);

    // THEN the result says the babyphone failed (to try again), not that the browser is refused
    expect(result).toEqual({ ok: false, reason: "babyphone-error" });
    expect(getPhoneId(localStorage)).toBeNull();
  });

  it.each<[string, FakeRoute]>([
    ["a 500", { status: 500 }],
    ["a 503 refusal", { status: 503, body: { detail: "Not ready.", code: "detection_starting" } }],
    ["a key that is not base64", { body: { public_key: "***" } }],
  ])("a failure of the babyphone when the key is asked for: %s", async (_case, route) => {
    // GIVEN a babyphone that does not give a usable key
    useFakeApi({ "GET /api/notifications/vapid-key": route });
    const { env, subscribe } = makeFakePush();

    // WHEN the notifications are enabled
    const result = await enableNotifications("Salon", env);

    // THEN nothing was subscribed, and the result says the babyphone failed
    expect(result).toEqual({ ok: false, reason: "babyphone-error" });
    expect(subscribe).not.toHaveBeenCalled();
  });

  it("an answer that is not a registration is a failure of the babyphone", async () => {
    // GIVEN a server that answers 200 with something else (the page of the app behind a proxy)
    useFakeApi({ ...pushRoutes(), "POST /api/notifications/subscriptions": { status: 200, body: { hello: "world" } } });
    const { env } = makeFakePush();

    // WHEN the notifications are enabled
    // THEN no id was given: the babyphone did not register the device
    expect(await enableNotifications("Salon", env)).toEqual({ ok: false, reason: "babyphone-error" });
  });

  it("an unreachable babyphone", async () => {
    // GIVEN a babyphone that cannot be reached when the subscription is sent
    useFakeApi({
      ...pushRoutes(),
      "POST /api/notifications/subscriptions": () => {
        throw new TypeError("Failed to fetch");
      },
    });
    const { env } = makeFakePush();

    // WHEN the notifications are enabled
    // THEN the result says the babyphone did not answer
    expect(await enableNotifications("Salon", env)).toEqual({ ok: false, reason: "unreachable" });
    expect(getPhoneId(localStorage)).toBeNull();
  });

  it("a 502 from nginx is an unreachable babyphone: the web service is stopped", async () => {
    // GIVEN nginx that answers 502 with its HTML page when the subscription is sent
    useFakeApi({
      ...pushRoutes(),
      "POST /api/notifications/subscriptions": () => new Response("<html>Bad gateway</html>", { status: 502 }),
    });
    const { env } = makeFakePush();

    // WHEN the notifications are enabled
    // THEN the result says the babyphone did not answer (not that it failed to register the device)
    expect(await enableNotifications("Salon", env)).toEqual({ ok: false, reason: "unreachable" });
    expect(getPhoneId(localStorage)).toBeNull();
  });

  it("an unreachable babyphone when the key is asked for", async () => {
    // GIVEN a babyphone that does not give its key
    useFakeApi({
      "GET /api/notifications/vapid-key": () => {
        throw new TypeError("Failed to fetch");
      },
    });
    const { env, subscribe } = makeFakePush();

    // WHEN the notifications are enabled
    // THEN nothing was subscribed: no key, no subscription
    expect(await enableNotifications("Salon", env)).toEqual({ ok: false, reason: "unreachable" });
    expect(subscribe).not.toHaveBeenCalled();
  });

  it("a browser that cannot subscribe is unsupported", async () => {
    // GIVEN a browser whose push service is not there (Brave without Google services, a block on the network…)
    useFakeApi(pushRoutes());
    const { env } = makeFakePush({
      subscribeError: new DOMException("Registration failed - push service error", "AbortError"),
    });

    // WHEN the notifications are enabled
    // THEN nothing was sent, and the result says the browser cannot
    expect(await enableNotifications("Salon", env)).toEqual({ ok: false, reason: "unsupported" });
    expect(getPhoneId(localStorage)).toBeNull();
  });

  it("a subscribe that the browser refuses for lack of permission is denied", async () => {
    // GIVEN a browser that says the permission is not there after all
    useFakeApi(pushRoutes());
    const { env } = makeFakePush({ subscribeError: new DOMException("denied", "NotAllowedError") });

    // WHEN the notifications are enabled
    // THEN it is a denied permission
    expect(await enableNotifications("Salon", env)).toEqual({ ok: false, reason: "denied" });
  });

  it("a browser without Web Push is unsupported, and nobody is asked", async () => {
    // GIVEN a browser with no Notification, PushManager or service worker
    useFakeApi({});
    const { env } = makeFakePush({ supported: false });

    // WHEN the notifications are enabled
    // THEN the result is `unsupported`
    expect(await enableNotifications("Salon", env)).toEqual({ ok: false, reason: "unsupported" });
  });

  it("a service worker that never comes ready is unsupported after the timeout", async () => {
    // GIVEN a page with no active service worker (`npm run dev` has none): `ready` never resolves
    vi.useFakeTimers();
    useFakeApi({});
    const { env, notification, subscribe } = makeFakePush({ workerReady: false });

    // WHEN the notifications are enabled, and the delay of a request goes by
    const result = enableNotifications("Salon", env);
    await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS - 1);
    // THEN it still waits, one millisecond before the end
    let settled = false;
    void result.then(() => {
      settled = true;
    });
    await vi.advanceTimersByTimeAsync(0);
    expect(settled).toBe(false);
    await vi.advanceTimersByTimeAsync(1);

    // THEN it gave up instead of hanging, having asked the permission first
    await expect(result).resolves.toEqual({ ok: false, reason: "unsupported" });
    expect(notification.requestPermission).toHaveBeenCalledTimes(1);
    expect(subscribe).not.toHaveBeenCalled();
  });

  it("leaves no timer behind when the service worker is ready", async () => {
    // GIVEN a service worker that is ready, and fake timers to count what is left
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    useFakeApi(pushRoutes());
    const { env, queryClient } = makeFakePush();
    // The cache of the answers keeps its own timer to forget an answer (`gcTime`): switched off, it does not count.
    queryClient.setDefaultOptions({ queries: { retry: false, gcTime: Infinity } });

    // WHEN the notifications are enabled
    const result = await enableNotifications("Salon", env);

    // THEN it worked, and no timer of the wait for the worker is pending
    expect(result.ok).toBe(true);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("reuses the subscription of the browser when it was made with the key of the babyphone", async () => {
    // GIVEN a subscription that the browser already has, made with this key
    useFakeApi(pushRoutes(9));
    const existing = fakeSubscription({ endpoint: "https://push.example/old" });
    const { env, subscribe } = makeFakePush({ existing });

    // WHEN the notifications are enabled
    const result = await enableNotifications("Salon", env);

    // THEN that subscription is the one sent, and no new one was made
    expect(result).toEqual({ ok: true, phoneId: 9 });
    expect(subscribe).not.toHaveBeenCalled();
    expect(existing.unsubscribe).not.toHaveBeenCalled();
  });

  it("replaces a subscription made with another key", async () => {
    // GIVEN a subscription made with another key (the data of the babyphone was wiped): `subscribe` would refuse it
    useFakeApi(pushRoutes());
    const existing = fakeSubscription({ keyBytes: new Uint8Array([9, 9, 9, 9]) });
    const { env, subscribe } = makeFakePush({ existing });

    // WHEN the notifications are enabled
    const result = await enableNotifications("Salon", env);

    // THEN the old subscription went first, then a new one was made with the key of the babyphone
    expect(existing.unsubscribe).toHaveBeenCalledTimes(1);
    expect(subscribe).toHaveBeenCalledWith({ userVisibleOnly: true, applicationServerKey: VAPID_KEY_BYTES });
    expect(result.ok).toBe(true);
  });

  it("a subscription that does not tell its key is taken as made with the right one", async () => {
    // GIVEN a browser whose subscription has no `applicationServerKey` to read
    useFakeApi(pushRoutes());
    const existing = fakeSubscription({ keyBytes: null });
    const { env, subscribe } = makeFakePush({ existing });

    // WHEN the notifications are enabled
    await enableNotifications("Salon", env);

    // THEN it is kept
    expect(existing.unsubscribe).not.toHaveBeenCalled();
    expect(subscribe).not.toHaveBeenCalled();
  });

  it("never throws either: what nobody planned for is a browser that cannot", async () => {
    // GIVEN a browser whose service worker fails in a way nobody planned
    useFakeApi({});
    const { env } = makeFakePush();
    const broken = { ...env, serviceWorker: { ready: Promise.reject(new Error("boom")) } };
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});

    // WHEN the notifications are enabled
    // THEN the result is `unsupported`, and the problem is logged for the developer
    await expect(enableNotifications("Salon", broken)).resolves.toEqual({ ok: false, reason: "unsupported" });
    expect(warn).toHaveBeenCalledTimes(1);
  });

  it("works without a storage: the result is the same, nothing is kept", async () => {
    // GIVEN a device whose browser refuses the storage
    useFakeApi(pushRoutes(5));
    const { env } = makeFakePush();

    // WHEN the notifications are enabled
    const result = await enableNotifications("Salon", { ...env, storage: null });

    // THEN it works, but the device keeps no id
    expect(result).toEqual({ ok: true, phoneId: 5 });
    expect(getPhoneId(localStorage)).toBeNull();
  });
});

describe("the key of the babyphone, preloaded before the tap", () => {
  /**
   * A browser and a babyphone that write what they do, in order, into `log`: the permission, the key asked for, the
   * subscription, the registration.
   */
  function loggingPush(permission: NotificationPermission = "default") {
    const log: string[] = [];
    // eslint-disable-next-line react-hooks/rules-of-hooks -- test helper, not a hook
    useFakeApi({
      "GET /api/notifications/vapid-key": () => {
        log.push("request: key");
        return Response.json({ public_key: VAPID_KEY });
      },
      "POST /api/notifications/subscriptions": () => {
        log.push("request: registration");
        return Response.json({ phone_id: 7, receives_alerts: true }, { status: 201 });
      },
    });
    const push = makeFakePush({ permission });
    push.notification.requestPermission.mockImplementation(async () => {
      log.push("permission");
      push.notification.permission = "granted";
      return "granted";
    });
    push.subscribe.mockImplementation(async () => {
      log.push("subscribe");
      return push.created;
    });
    return { ...push, log };
  }

  it("with a key preloaded, subscribe is called without any request in between", async () => {
    // GIVEN a key that was preloaded when the screen showed (so that the tap has no network call to wait for)
    const { env, log } = loggingPush();
    await preloadKey(env);
    log.length = 0;

    // WHEN the notifications are enabled
    const result = await enableNotifications("Salon", env);

    // THEN the key was not asked for again: permission, then subscribe, and only then the registration
    expect(result.ok).toBe(true);
    expect(log).toEqual(["permission", "subscribe", "request: registration"]);
  });

  it("without a preloaded key, it asks for the key itself before subscribing", async () => {
    // GIVEN a screen that could not preload the key (the babyphone did not answer in time, or the tap came too soon)
    const { env, log } = loggingPush();

    // WHEN the notifications are enabled
    const result = await enableNotifications("Salon", env);

    // THEN the key was asked for after the permission, as a fallback
    expect(result.ok).toBe(true);
    expect(log).toEqual(["permission", "request: key", "subscribe", "request: registration"]);
  });

  it("joins a preload that is still on its way instead of asking twice", async () => {
    // GIVEN a preload that has started and not finished
    const { env, log } = loggingPush();
    const preload = preloadKey(env);

    // WHEN the notifications are enabled at once
    const result = await enableNotifications("Salon", env);
    await preload;

    // THEN the key was asked for once, and the subscription used it
    expect(result.ok).toBe(true);
    expect(log.filter((entry) => entry === "request: key")).toHaveLength(1);
  });

  it("preloading puts the key into the cache of the answers, as bytes the subscription can use", async () => {
    // GIVEN a babyphone that gives its key
    const { env, subscribe } = loggingPush();

    // WHEN the key is preloaded, then the notifications are enabled
    await preloadKey(env);
    await enableNotifications("Salon", env);

    // THEN the subscription was made with the key of the babyphone
    expect(subscribe).toHaveBeenCalledWith({ userVisibleOnly: true, applicationServerKey: VAPID_KEY_BYTES });
  });

  it("a preload that failed leaves the tap to ask for the key itself", async () => {
    // GIVEN a babyphone that does not answer the first time
    let answer = false;
    const log: string[] = [];
    useFakeApi({
      "GET /api/notifications/vapid-key": () => {
        log.push("request: key");
        if (!answer) {
          throw new TypeError("Failed to fetch");
        }
        return Response.json({ public_key: VAPID_KEY });
      },
      "POST /api/notifications/subscriptions": { status: 201, body: { phone_id: 7, receives_alerts: true } },
    });
    const { env } = makeFakePush();

    // WHEN the key is preloaded and fails
    await expect(preloadKey(env)).resolves.toBeUndefined();

    // THEN the tap is not lost: it asks for the key itself, and works
    answer = true;
    expect((await enableNotifications("Salon", env)).ok).toBe(true);
    expect(log).toEqual(["request: key", "request: key"]);
  });

  it("the key asked for in the tap is not retried after a failure, whatever the cache of the app does", async () => {
    // GIVEN a cache of the answers that retries a failed query once (as the one of the app does), and a babyphone that does not answer
    let keys = 0;
    useFakeApi({
      "GET /api/notifications/vapid-key": () => {
        keys += 1;
        throw new TypeError("Failed to fetch");
      },
    });
    const { env, queryClient } = makeFakePush();
    queryClient.setDefaultOptions({ queries: { retry: 1, retryDelay: 0 } });

    // WHEN the notifications are enabled
    const result = await enableNotifications("Salon", env);

    // THEN the parent is told at once: the key was asked for once
    expect(result).toEqual({ ok: false, reason: "unreachable" });
    expect(keys).toBe(1);
  });

  it("resend reads the key again, whatever was preloaded: nobody is tapping", async () => {
    // GIVEN a key that was preloaded earlier in the session, and a permission already granted
    const { env, log } = loggingPush("granted");
    await preloadKey(env);
    log.length = 0;

    // WHEN the subscription is sent again
    await resendSubscription("Salon", env);

    // THEN the key was asked for again, since the babyphone may have changed it
    expect(log).toEqual(["request: key", "subscribe", "request: registration"]);
  });
});

describe("resendSubscription", () => {
  it("resend posts the current subscription silently", async () => {
    // GIVEN a granted permission, a subscription the browser has, and a babyphone that gives the id 12
    const requests: Request[] = [];
    useFakeApi({
      ...pushRoutes(),
      "POST /api/notifications/subscriptions": recordingRoute(requests, { phone_id: 12, receives_alerts: true }),
    });
    const existing = fakeSubscription({ endpoint: "https://push.example/current" });
    const { env, notification, subscribe } = makeFakePush({ permission: "granted", existing });
    setPhoneId(localStorage, 7);

    // WHEN the subscription is sent again
    const outcome = await resendSubscription("Salon", env);

    // THEN it says that the babyphone has it
    expect(outcome).toBe("sent");
    // AND the current subscription went to the babyphone, with the name
    expect(requests).toHaveLength(1);
    expect(await requests[0].json()).toEqual({
      name: "Salon",
      endpoint: "https://push.example/current",
      keys: { p256dh: "P256DH-KEY", auth: "AUTH-KEY" },
    });
    // AND nobody was asked, and no new subscription was made
    expect(notification.requestPermission).not.toHaveBeenCalled();
    expect(subscribe).not.toHaveBeenCalled();
    // AND the id that the babyphone gave replaces the one of the device
    expect(getPhoneId(localStorage)).toBe(12);
  });

  it("resend makes a new subscription when the browser lost its own", async () => {
    // GIVEN a granted permission and no subscription any more
    const requests: Request[] = [];
    useFakeApi({
      ...pushRoutes(),
      "POST /api/notifications/subscriptions": recordingRoute(requests, { phone_id: 3, receives_alerts: true }),
    });
    const { env, subscribe, created } = makeFakePush({ permission: "granted" });

    // WHEN the subscription is sent again
    // THEN it says that the babyphone has it
    expect(await resendSubscription("Salon", env)).toBe("sent");

    // AND a new one was made with the key of the babyphone, and sent
    expect(subscribe).toHaveBeenCalledWith({ userVisibleOnly: true, applicationServerKey: VAPID_KEY_BYTES });
    expect((await requests[0].json()).endpoint).toBe(created.toJSON().endpoint);
    expect(getPhoneId(localStorage)).toBe(3);
  });

  it.each([["default"], ["denied"]] as const)("resend is skipped without permission: %s", async (permission) => {
    // GIVEN a permission that is not granted (any request would fail the test: the fake API has no route)
    useFakeApi({});
    const { env, notification, getSubscription, subscribe } = makeFakePush({ permission });

    // WHEN the subscription is sent again
    const outcome = await resendSubscription("Salon", env);

    // THEN it says that it was skipped, and nothing happened: nobody was asked, nothing was subscribed or sent
    expect(outcome).toBe("skipped");
    expect(notification.requestPermission).not.toHaveBeenCalled();
    expect(getSubscription).not.toHaveBeenCalled();
    expect(subscribe).not.toHaveBeenCalled();
  });

  it("resend is skipped in a browser without Web Push", async () => {
    // GIVEN a browser that cannot do Web Push
    useFakeApi({});
    const { env } = makeFakePush({ supported: false });

    // WHEN the subscription is sent again
    // THEN nothing is thrown, nothing is sent, and it says that it was skipped
    await expect(resendSubscription("Salon", env)).resolves.toBe("skipped");
  });

  it("resend says nothing when the babyphone cannot be reached, and keeps the old id", async () => {
    // GIVEN a babyphone that does not answer
    useFakeApi({
      "GET /api/notifications/vapid-key": () => {
        throw new TypeError("Failed to fetch");
      },
    });
    const { env } = makeFakePush({ permission: "granted", existing: fakeSubscription() });
    setPhoneId(localStorage, 7);
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});

    // WHEN the subscription is sent again
    // THEN nothing is thrown, it says that it failed, and nothing is logged as a problem of the app
    await expect(resendSubscription("Salon", env)).resolves.toBe("failed");
    expect(getPhoneId(localStorage)).toBe(7);
    expect(warn).not.toHaveBeenCalled();
  });

  it.each<[string, FakeRoute]>([
    ["a 500", { status: 500 }],
    ["a refusal", { status: 409, body: { detail: "The babyphone is in maintenance.", code: "maintenance" } }],
    ["a 422: the babyphone refuses this browser", { status: 422, body: { detail: "Unusable subscription." } }],
    ["a babyphone that does not answer", () => Promise.reject(new TypeError("Failed to fetch"))],
  ])("resend failed when the registration came to nothing: %s", async (_case, route) => {
    // GIVEN a granted permission, and a babyphone that does not register the subscription
    useFakeApi({ ...pushRoutes(), "POST /api/notifications/subscriptions": route });
    const { env } = makeFakePush({ permission: "granted", existing: fakeSubscription() });
    setPhoneId(localStorage, 7);

    // WHEN the subscription is sent again
    // THEN nothing is thrown, it says that it failed, and the device keeps its id
    await expect(resendSubscription("Salon", env)).resolves.toBe("failed");
    expect(getPhoneId(localStorage)).toBe(7);
  });

  it("resend failed when the browser cannot subscribe", async () => {
    // GIVEN a granted permission, no subscription, and a browser that refuses to make one
    useFakeApi(pushRoutes());
    const { env } = makeFakePush({ permission: "granted", subscribeError: new Error("push service unreachable") });

    // WHEN the subscription is sent again
    // THEN it says that it failed
    await expect(resendSubscription("Salon", env)).resolves.toBe("failed");
  });

  it("resend never throws, whatever goes wrong inside the browser", async () => {
    // GIVEN a browser whose service worker fails in a way nobody planned
    useFakeApi(pushRoutes());
    const { env } = makeFakePush({ permission: "granted" });
    const broken = { ...env, serviceWorker: { ready: Promise.reject(new Error("boom")) } };
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});

    // WHEN the subscription is sent again
    // THEN nothing is thrown, it says that it failed (the problem is logged for the developer, never shown)
    await expect(resendSubscription("Salon", broken)).resolves.toBe("failed");
    expect(warn).toHaveBeenCalledTimes(1);
  });

  it("resend gives up after the timeout when there is no service worker", async () => {
    // GIVEN a granted permission and a service worker that never comes ready
    vi.useFakeTimers();
    useFakeApi({});
    const { env } = makeFakePush({ permission: "granted", workerReady: false });

    // WHEN the subscription is sent again, and the delay of a request goes by
    const done = resendSubscription("Salon", env);
    await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS);

    // THEN it ended, and says that it failed
    await expect(done).resolves.toBe("failed");
  });
});

describe("telling the screens that the notifications changed", () => {
  it("enabling tells them once the device has its id", async () => {
    // GIVEN a screen that follows the notifications, and a babyphone that registers the phone 7
    useFakeApi(pushRoutes(7));
    const { env } = makeFakePush();
    const listener = vi.fn(() => expect(getPhoneId(localStorage)).toBe(7));
    const stop = subscribeToNotificationsChange(listener);

    // WHEN the notifications are enabled
    await enableNotifications("Salon", env);
    stop();

    // THEN the screen was told, after the id was kept
    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("a screen that throws when it is told does not turn a registered device into a failure", async () => {
    // GIVEN a screen that throws when it is told, and a babyphone that registers the phone 7
    useFakeApi(pushRoutes(7));
    const { env } = makeFakePush({ permission: "granted", existing: fakeSubscription() });
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const stop = subscribeToNotificationsChange(() => {
      throw new Error("boom");
    });

    // WHEN the subscription is sent again, and the notifications are enabled
    const resent = await resendSubscription("Salon", env);
    const enabled = await enableNotifications("Salon", makeFakePush({ answer: "granted" }).env);
    stop();

    // THEN both went through, whatever the screen did
    expect(resent).toBe("sent");
    expect(enabled).toEqual({ ok: true, phoneId: 7 });
    expect(getPhoneId(localStorage)).toBe(7);
    warn.mockRestore();
  });

  it("a refusal tells nobody: nothing changed", async () => {
    // GIVEN a screen that follows the notifications, and a parent who refuses
    useFakeApi({});
    const { env } = makeFakePush({ answer: "denied" });
    const listener = vi.fn();
    const stop = subscribeToNotificationsChange(listener);

    // WHEN the notifications are enabled
    await enableNotifications("Salon", env);
    stop();

    // THEN the screen was not told
    expect(listener).not.toHaveBeenCalled();
  });

  it("a babyphone that does not answer tells nobody either", async () => {
    // GIVEN a babyphone that does not answer the registration
    useFakeApi({
      ...pushRoutes(),
      "POST /api/notifications/subscriptions": () => Promise.reject(new TypeError("Failed to fetch")),
    });
    const { env } = makeFakePush();
    const listener = vi.fn();
    const stop = subscribeToNotificationsChange(listener);

    // WHEN the notifications are enabled
    await enableNotifications("Salon", env);
    stop();

    // THEN the screen was not told: the device has no id
    expect(listener).not.toHaveBeenCalled();
  });

  it("sending the subscription again tells them too: the id may have changed", async () => {
    // GIVEN a granted permission, and a babyphone that gives a new id
    useFakeApi(pushRoutes(12));
    const { env } = makeFakePush({ permission: "granted" });
    const listener = vi.fn();
    const stop = subscribeToNotificationsChange(listener);

    // WHEN the subscription is sent again
    await resendSubscription("Salon", env);
    stop();

    // THEN the screens that read the id were told
    expect(listener).toHaveBeenCalledTimes(1);
  });
});
