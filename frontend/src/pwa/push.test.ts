import { describe, expect, it, vi } from "vitest";

import {
  NON_APP_PATHS,
  navigateOf,
  openNotificationTarget,
  parsePushPayload,
  type WindowClientLike,
  type WindowClientsLike,
} from "./push.ts";

/** The address of the app in these tests. */
const ORIGIN = "https://marmotte.test";

/** A window of the app, whose `focus()` and `navigate()` are spies; `calls` lists them in the order they happen. */
function fakeWindow(url: string, calls: string[] = []): WindowClientLike {
  return {
    url,
    focus: vi.fn(() => {
      calls.push("focus");
      return Promise.resolve();
    }),
    navigate: vi.fn(() => {
      calls.push("navigate");
      return Promise.resolve();
    }),
  };
}

/** The clients of a worker: the given windows are open, and `openWindow` is a spy. */
function fakeClients(windows: WindowClientLike[]): WindowClientsLike {
  return {
    matchAll: vi.fn(() => Promise.resolve(windows)),
    openWindow: vi.fn(() => Promise.resolve()),
  };
}

describe("parsePushPayload", () => {
  it("parses the declarative payload of the babyphone", () => {
    // GIVEN the message the babyphone sends for a cry
    const text = JSON.stringify({
      web_push: 8030,
      notification: {
        title: "Bébé pleure",
        body: "Entendu à 14:32",
        lang: "fr-FR",
        navigate: "https://x.example/live",
        tag: "0b6f5c1a2d3e4f708192a3b4c5d6e7f8",
      },
    });

    // WHEN it is parsed
    const { title, options } = parsePushPayload(text);

    // THEN the title, the body, the language and the tag are taken, and the address to open is kept for the tap
    expect(title).toBe("Bébé pleure");
    expect(options).toEqual({
      body: "Entendu à 14:32",
      lang: "fr-FR",
      tag: "0b6f5c1a2d3e4f708192a3b4c5d6e7f8",
      data: { navigate: "https://x.example/live" },
    });
  });

  it.each([
    ["no payload", null],
    ["a payload that is not JSON", "{"],
    ["a JSON without notification", JSON.stringify({ web_push: 8030 })],
    ["a notification without title", JSON.stringify({ web_push: 8030, notification: { body: "x" } })],
    ["a JSON of another kind of message", JSON.stringify({ notification: { title: "x" } })],
  ])("falls back on an unreadable payload: %s", (_name, text) => {
    // GIVEN a payload the app cannot read

    // WHEN it is parsed
    const shown = parsePushPayload(text);

    // THEN a notification is still shown (a push that shows nothing is penalised), and a tap opens the app
    expect(shown).toEqual({ title: "Marmotte", options: { data: { navigate: "/" } } });
  });

  it("keeps only the fields that are texts", () => {
    // GIVEN a notification whose body and tag are not texts, and without an address
    const text = JSON.stringify({ web_push: 8030, notification: { title: "T", body: 3, tag: ["a"] } });

    // WHEN it is parsed
    const { options } = parsePushPayload(text);

    // THEN they are left out, and a tap opens the app
    expect(options).toEqual({ data: { navigate: "/" } });
  });
});

describe("navigateOf", () => {
  it("reads the address kept with a notification", () => {
    // GIVEN the data of a notification shown by this worker, and some data that is not
    // WHEN the address is read
    // THEN the address is given, or the app when there is none
    expect(navigateOf({ navigate: "https://x.example/live" })).toBe("https://x.example/live");
    expect(navigateOf(undefined)).toBe("/");
    expect(navigateOf({ navigate: 3 })).toBe("/");
  });
});

describe("openNotificationTarget", () => {
  it("focuses and navigates an open window", async () => {
    // GIVEN a window of the app is open
    const calls: string[] = [];
    const window = fakeWindow(`${ORIGIN}/phones`, calls);
    const clients = fakeClients([window]);

    // WHEN the notification is touched
    await openNotificationTarget(clients, `${ORIGIN}/live`, ORIGIN);

    // THEN only the windows this worker controls were asked for (`navigate()` refuses the others),
    // the window comes to the front, then goes to the address, and no other window opens
    expect(clients.matchAll).toHaveBeenCalledWith({ type: "window", includeUncontrolled: false });
    expect(calls).toEqual(["focus", "navigate"]);
    expect(window.navigate).toHaveBeenCalledWith(`${ORIGIN}/live`);
    expect(clients.openWindow).not.toHaveBeenCalled();
  });

  it.each(["/welcome", "/phones", "/live"])(
    "only brings an open window to the front when the notification opens the app: window on %s",
    async (path) => {
      // GIVEN a window of the app is open on a screen (the first launch included), and the notification only points to
      // the app (the test notification): navigating would reload the page and the parent would lose their place
      const calls: string[] = [];
      const window = fakeWindow(`${ORIGIN}${path}`, calls);
      const clients = fakeClients([window]);

      // WHEN the notification is touched
      await openNotificationTarget(clients, "/", ORIGIN);

      // THEN the window comes to the front, and goes nowhere: no navigation, no new window
      expect(calls).toEqual(["focus"]);
      expect(window.navigate).not.toHaveBeenCalled();
      expect(clients.openWindow).not.toHaveBeenCalled();
    },
  );

  it("opens a window on the app when none is open and the notification only points to the app", async () => {
    // GIVEN no window of the app is open
    const clients = fakeClients([]);

    // WHEN a notification that points to the root is touched
    await openNotificationTarget(clients, `${ORIGIN}/`, ORIGIN);

    // THEN a window opens on the root
    expect(clients.openWindow).toHaveBeenCalledWith(`${ORIGIN}/`);
  });

  it("brings the window to the front, without navigating, when a target on another origin falls back on /", async () => {
    // GIVEN an open window, and a notification that points to another site (it becomes the root of the app)
    const calls: string[] = [];
    const window = fakeWindow(`${ORIGIN}/phones`, calls);
    const clients = fakeClients([window]);

    // WHEN it is touched
    await openNotificationTarget(clients, "https://evil.example/live", ORIGIN);

    // THEN the window is put in front and stays where it is
    expect(calls).toEqual(["focus"]);
  });

  it("opens a window when none is open", async () => {
    // GIVEN no window of the app is open
    const clients = fakeClients([]);

    // WHEN the notification is touched
    await openNotificationTarget(clients, `${ORIGIN}/live`, ORIGIN);

    // THEN a window opens on the address
    expect(clients.openWindow).toHaveBeenCalledWith(`${ORIGIN}/live`);
  });

  it("leaves alone a window that is not the app", async () => {
    // GIVEN the only open windows are a page of the API and a page of another site
    const docs = fakeWindow(`${ORIGIN}/api/docs`);
    const other = fakeWindow("https://other.example/live");
    const clients = fakeClients([docs, other]);

    // WHEN the notification is touched
    await openNotificationTarget(clients, `${ORIGIN}/live`, ORIGIN);

    // THEN neither is taken, and a window opens
    expect(docs.focus).not.toHaveBeenCalled();
    expect(docs.navigate).not.toHaveBeenCalled();
    expect(other.navigate).not.toHaveBeenCalled();
    expect(clients.openWindow).toHaveBeenCalledWith(`${ORIGIN}/live`);
  });

  it("replaces a target on another origin with /", async () => {
    // GIVEN a notification that points to another site, whatever its payload says
    const clients = fakeClients([]);

    // WHEN it is touched
    await openNotificationTarget(clients, "https://evil.example/live", ORIGIN);

    // THEN the window opens on the root of the app
    expect(clients.openWindow).toHaveBeenCalledWith(`${ORIGIN}/`);
  });

  it("resolves a relative target on the origin of the app", async () => {
    // GIVEN a notification with a path
    const clients = fakeClients([]);

    // WHEN it is touched
    await openNotificationTarget(clients, "/live", ORIGIN);

    // THEN the window opens on that path of the app
    expect(clients.openWindow).toHaveBeenCalledWith(`${ORIGIN}/live`);
  });

  it("goes on when the window cannot be put in front", async () => {
    // GIVEN a window whose focus() is refused (no tap is being handled any more)
    const window = fakeWindow(`${ORIGIN}/`);
    vi.mocked(window.focus).mockRejectedValue(new DOMException("No interaction", "InvalidAccessError"));
    const clients = fakeClients([window]);

    // WHEN the notification is touched
    await openNotificationTarget(clients, `${ORIGIN}/live`, ORIGIN);

    // THEN the window is still sent to the address
    expect(window.navigate).toHaveBeenCalledWith(`${ORIGIN}/live`);
  });

  it("opens a window when the open one cannot be navigated", async () => {
    // GIVEN a window this worker does not control: navigate() is refused
    const window = fakeWindow(`${ORIGIN}/`);
    vi.mocked(window.navigate).mockRejectedValue(new TypeError("Not controlled"));
    const clients = fakeClients([window]);

    // WHEN the notification is touched
    await openNotificationTarget(clients, `${ORIGIN}/live`, ORIGIN);

    // THEN a window opens on the address instead
    expect(clients.openWindow).toHaveBeenCalledWith(`${ORIGIN}/live`);
  });
});

describe("NON_APP_PATHS", () => {
  it("names the addresses the back serves itself", () => {
    // GIVEN the paths the back never answers with the app
    // WHEN each is checked, and a route of the app
    const isNotApp = (path: string): boolean => NON_APP_PATHS.some((pattern) => pattern.test(path));

    // THEN the API, the test pages and the admin are not the app
    expect(isNotApp("/api/state")).toBe(true);
    expect(isNotApp("/push-test/")).toBe(true);
    expect(isNotApp("/live-test/")).toBe(true);
    expect(isNotApp("/admin/login/")).toBe(true);
    expect(isNotApp("/live")).toBe(false);
    expect(isNotApp("/apiary")).toBe(false);
  });
});
