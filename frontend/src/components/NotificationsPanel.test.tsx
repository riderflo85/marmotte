import { QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { getVapidKeyOptions } from "../api/generated/@tanstack/react-query.gen";
import { setSubscribed } from "../device/identity.ts";
import { SUBSCRIBE_TIMEOUT_MS } from "../device/notifications.ts";
import type { Platform } from "../device/platform.ts";
import { useFakeApi } from "../test/fakeApi.ts";
import { makeFakePush, type FakePushOptions, pushRoutes, VAPID_KEY } from "../test/fakePush.ts";
import { NotificationsPanel } from "./NotificationsPanel.tsx";

const DESKTOP: Platform = { kind: "desktop", installed: false, iosNotInstalled: false };
const IPHONE_IN_SAFARI: Platform = { kind: "iphone", installed: false, iosNotInstalled: true };

/** The message that says what the browser of a phone cannot do, as the parents read it. */
const REFUSED_BY_BABYPHONE =
  "Ce navigateur ne peut pas recevoir les notifications de Marmotte ; utilise Chrome, Firefox ou Safari.";

/**
 * Renders the panel for the phone "Salon", on a desktop unless `platform` says otherwise, with the babyphone answering
 * `routes` (one that knows its key and registers the phone 7 by default): the panel preloads the key when it shows.
 */
function renderPanel(
  options: FakePushOptions = {},
  platform: Platform = DESKTOP,
  routes: Parameters<typeof useFakeApi>[0] = pushRoutes(),
) {
  // eslint-disable-next-line react-hooks/rules-of-hooks -- test helper, not a hook
  useFakeApi(routes);
  const push = makeFakePush(options);
  const onEnabled = vi.fn();
  render(
    <QueryClientProvider client={push.queryClient}>
      <NotificationsPanel platform={platform} env={push.env} onEnabled={onEnabled} />
    </QueryClientProvider>,
  );
  return { ...push, onEnabled };
}

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("NotificationsPanel", () => {
  it("an iPhone in a tab is told to install the app first, and cannot enable", () => {
    // GIVEN Safari of an iPhone, without installation
    renderPanel({ supported: false }, IPHONE_IN_SAFARI);

    // THEN the panel says to install first, and offers no button
    expect(screen.getByText(/installe d'abord Marmotte/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("a browser that cannot do Web Push says so, and cannot enable", () => {
    // GIVEN a browser with no Web Push
    renderPanel({ supported: false });

    // THEN the panel says the browser cannot subscribe, and offers no button
    expect(screen.getByText(/ne sait pas s'abonner/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("offers to enable while the notifications are not enabled", () => {
    // GIVEN a browser that can, and a parent who was never asked
    renderPanel();

    // THEN there is "Activer" and no test to send yet
    expect(screen.getByRole("status")).toHaveTextContent("pas encore activées");
    expect(screen.getByRole("button", { name: "Activer" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Envoyer un test" })).not.toBeInTheDocument();
  });

  it("enables on the tap: the permission is asked at once, then the panel shows it is on", async () => {
    // GIVEN a browser that can, and a babyphone that registers the phone 7
    const { notification, onEnabled } = renderPanel({}, DESKTOP, pushRoutes(7));

    // WHEN the parent taps "Activer"
    fireEvent.click(screen.getByRole("button", { name: "Activer" }));

    // THEN the permission was asked inside the tap, before anything is awaited
    expect(notification.requestPermission).toHaveBeenCalledTimes(1);
    // AND once the babyphone answered, the panel says the notifications are on and offers the test
    expect(await screen.findByText(/sont activées sur cet appareil/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Envoyer un test" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Activer" })).not.toBeInTheDocument();
    expect(onEnabled).toHaveBeenCalledTimes(1);
  });

  it("waits while the permission is asked", () => {
    // GIVEN a prompt that the parent has not answered yet
    const { notification } = renderPanel();
    notification.requestPermission.mockReturnValue(new Promise(() => {}));

    // WHEN the parent taps "Activer"
    fireEvent.click(screen.getByRole("button", { name: "Activer" }));

    // THEN the button waits, so that a second tap does not ask again
    expect(screen.getByRole("button", { name: "Activer" })).toBeDisabled();
  });

  it("says that the browser does not answer, and gives the button back", async () => {
    // GIVEN a browser whose push service never answers
    vi.useFakeTimers();
    const { subscribe } = renderPanel();
    subscribe.mockReturnValue(new Promise(() => {}));

    // WHEN the parent taps "Activer", and the delay goes by
    fireEvent.click(screen.getByRole("button", { name: "Activer" }));
    await act(() => vi.advanceTimersByTimeAsync(SUBSCRIBE_TIMEOUT_MS));

    // THEN the panel says it, and "Activer" can be tapped again
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Le navigateur n'a pas répondu. Vérifie que cet appareil a internet, puis réessaie.",
    );
    expect(screen.getByRole("button", { name: "Activer" })).toBeEnabled();
  });

  it("shows the notifications as on, and no failure, when the browser answers after the delay", async () => {
    // GIVEN a parent who was told that the browser did not answer, and a babyphone that takes 100 ms to register: the
    // panel has nothing else to render for by then
    vi.useFakeTimers();
    const { subscribe, getSubscription, created } = renderPanel({}, DESKTOP, {
      ...pushRoutes(),
      "POST /api/notifications/subscriptions": () =>
        new Promise((resolve) =>
          setTimeout(() => resolve(Response.json({ phone_id: 7, receives_alerts: true }, { status: 201 })), 100),
        ),
    });
    let answer = (): void => {};
    subscribe.mockReturnValue(
      new Promise((resolve) => {
        answer = () => {
          getSubscription.mockResolvedValue(created);
          resolve(created);
        };
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Activer" }));
    await act(() => vi.advanceTimersByTimeAsync(SUBSCRIBE_TIMEOUT_MS));
    expect(screen.getByRole("alert")).toHaveTextContent("Le navigateur n'a pas répondu");

    // WHEN the browser answers at last
    answer();
    await act(() => vi.advanceTimersByTimeAsync(200));

    // THEN the panel follows: the notifications are on, and nothing says otherwise
    expect(screen.getByRole("status")).toHaveTextContent("Les notifications sont activées sur cet appareil.");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows the notifications as on when the device already has the permission and is registered", () => {
    // GIVEN a device that was set up before
    const push = makeFakePush({ permission: "granted" });
    setSubscribed(localStorage);
    render(
      <QueryClientProvider client={push.queryClient}>
        <NotificationsPanel platform={DESKTOP} env={push.env} />
      </QueryClientProvider>,
    );

    // THEN the panel says they are on, and offers the test
    expect(screen.getByRole("status")).toHaveTextContent("sont activées sur cet appareil");
    expect(screen.getByRole("button", { name: "Envoyer un test" })).toBeInTheDocument();
  });

  it("offers to enable again when the permission is granted and the babyphone never had its subscription", () => {
    // GIVEN a browser that allowed the notifications, on a device that never registered
    renderPanel({ permission: "granted" });

    // THEN it is not on: "Activer" registers the device
    expect(screen.getByRole("button", { name: "Activer" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Envoyer un test" })).not.toBeInTheDocument();
  });

  it("explains how to unblock when the browser already blocks the notifications", () => {
    // GIVEN a permission refused earlier: the browser will not ask again
    renderPanel({ permission: "denied" });

    // THEN the panel explains what to do in the settings, with no button that could not work
    expect(screen.getByText(/pas autorisées pour Marmotte/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("a parent who refuses the prompt is told how to allow it, once", async () => {
    // GIVEN a browser that can
    renderPanel({ answer: "denied" });

    // WHEN the parent taps "Activer" and refuses
    fireEvent.click(screen.getByRole("button", { name: "Activer" }));

    // THEN the explanation shows once, and there is nothing more to tap
    expect(await screen.findByText(/pas autorisées pour Marmotte/)).toBeInTheDocument();
    expect(screen.getAllByText(/pas autorisées pour Marmotte/)).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Activer" })).not.toBeInTheDocument();
  });

  it("a prompt closed without an answer says so and lets the parent try again", async () => {
    // GIVEN a browser that can
    renderPanel({ answer: "default" });

    // WHEN the parent taps "Activer" and closes the prompt
    fireEvent.click(screen.getByRole("button", { name: "Activer" }));

    // THEN the explanation shows, and "Activer" is still there
    expect(await screen.findByRole("alert")).toHaveTextContent("pas autorisées pour Marmotte");
    expect(screen.getByRole("button", { name: "Activer" })).toBeEnabled();
  });

  it.each<[string, FakePushOptions, Parameters<typeof useFakeApi>[0], string | RegExp]>([
    [
      "unsupported",
      { subscribeError: new DOMException("push service error", "AbortError") },
      pushRoutes(),
      /ne sait pas s'abonner/,
    ],
    [
      "refused-by-babyphone",
      {},
      { ...pushRoutes(), "POST /api/notifications/subscriptions": { status: 422, body: { detail: [] } } },
      REFUSED_BY_BABYPHONE,
    ],
    [
      "babyphone-error",
      {},
      { ...pushRoutes(), "POST /api/notifications/subscriptions": { status: 500 } },
      "Le babyphone n'a pas pu enregistrer cet appareil. Réessaie dans un instant.",
    ],
    [
      "unreachable",
      {},
      {
        ...pushRoutes(),
        "POST /api/notifications/subscriptions": () => {
          throw new TypeError("Failed to fetch");
        },
      },
      /Le babyphone ne répond pas/,
    ],
  ])("says what went wrong: %s", async (_reason, options, routes, message) => {
    // GIVEN a browser, and a babyphone, that fail in one way
    renderPanel(options, DESKTOP, routes);

    // WHEN the parent taps "Activer"
    fireEvent.click(screen.getByRole("button", { name: "Activer" }));

    // THEN the panel says what went wrong, and "Activer" stays for another try
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(message);
    expect(screen.getByRole("button", { name: "Activer" })).toBeEnabled();
  });
});

describe("NotificationsPanel, the key of the babyphone", () => {
  /** Routes that count how many times the key was asked for. */
  function countingRoutes() {
    const counter = { keys: 0 };
    const routes = {
      ...pushRoutes(),
      "GET /api/notifications/vapid-key": () => {
        counter.keys += 1;
        return Response.json({ public_key: VAPID_KEY });
      },
    };
    return { counter, routes };
  }

  it("preloads the key when it offers Activer, so that the tap needs no request before subscribing", async () => {
    // GIVEN a panel that offers "Activer"
    const { counter, routes } = countingRoutes();
    const { queryClient } = renderPanel({}, DESKTOP, routes);

    // THEN the key is asked for as the panel shows, and kept in the cache of the answers
    await waitFor(() =>
      expect(queryClient.getQueryData(getVapidKeyOptions().queryKey)).toEqual({ public_key: VAPID_KEY }),
    );
    expect(counter.keys).toBe(1);

    // WHEN the parent taps "Activer"
    fireEvent.click(screen.getByRole("button", { name: "Activer" }));
    await screen.findByText(/sont activées/);

    // THEN the key was not asked for again
    expect(counter.keys).toBe(1);
  });

  it("keeps the key in the cache for as long as Activer is offered, past the time the cache keeps an answer nobody watches", async () => {
    // GIVEN a panel that offers "Activer", and a cache that forgets an answer nobody watches after 5 min (the default)
    vi.useFakeTimers();
    const { counter, routes } = countingRoutes();
    const { queryClient } = renderPanel({}, DESKTOP, routes);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    const key = getVapidKeyOptions().queryKey;
    expect(queryClient.getQueryData(key)).toEqual({ public_key: VAPID_KEY });

    // WHEN the panel stays open much longer than that
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30 * 60_000);
    });

    // THEN the key is still there for the tap, and was asked for once
    expect(queryClient.getQueryData(key)).toEqual({ public_key: VAPID_KEY });
    expect(counter.keys).toBe(1);
  });

  it("watches the key while Activer is offered, and lets it go when the panel goes", async () => {
    // GIVEN a panel that offers "Activer"
    const { routes } = countingRoutes();
    const { queryClient } = renderPanel({}, DESKTOP, routes);
    const key = getVapidKeyOptions().queryKey;
    await waitFor(() => expect(queryClient.getQueryData(key)).toBeDefined());

    // THEN something watches the key in the cache
    expect(queryClient.getQueryCache().find({ queryKey: key })?.getObserversCount()).toBe(1);

    // WHEN the panel goes away
    cleanup();

    // THEN nothing watches it any more: the cache may forget it in time
    expect(queryClient.getQueryCache().find({ queryKey: key })?.getObserversCount()).toBe(0);
  });

  it.each([
    ["the notifications are blocked by the browser", { permission: "denied" }, DESKTOP],
    ["the browser cannot do Web Push", { supported: false }, DESKTOP],
    ["the app is not installed on an iPhone", { supported: false }, IPHONE_IN_SAFARI],
  ] as const)("does not preload the key when %s", async (_case, options, platform) => {
    // GIVEN a panel that offers no "Activer"
    const { counter, routes } = countingRoutes();
    renderPanel(options, platform, routes);

    // WHEN a moment goes by
    await act(async () => {});

    // THEN the key was not asked for
    expect(counter.keys).toBe(0);
  });
});

describe("NotificationsPanel, the test notification", () => {
  /** A device whose notifications are on, with the babyphone answering `testRoute`. */
  function renderEnabled(testRoute: Parameters<typeof useFakeApi>[0][string]) {
    // eslint-disable-next-line react-hooks/rules-of-hooks -- test helper, not a hook
    useFakeApi({ "POST /api/notifications/test": testRoute });
    const push = makeFakePush({ permission: "granted" });
    setSubscribed(localStorage);
    render(
      <QueryClientProvider client={push.queryClient}>
        <NotificationsPanel platform={DESKTOP} env={push.env} />
      </QueryClientProvider>,
    );
  }

  it.each([
    [0, "Test créé, mais aucun appareil ne peut le recevoir."],
    [1, "Test envoyé à 1 appareil."],
    [2, "Test envoyé à 2 appareils."],
  ])("says how many devices the test reaches: %i", async (recipients, text) => {
    // GIVEN a device whose notifications are on, and a babyphone that sends the test to `recipients` devices
    renderEnabled({ body: { notification_id: "n-1", recipients } });

    // WHEN the parent taps "Envoyer un test"
    fireEvent.click(screen.getByRole("button", { name: "Envoyer un test" }));

    // THEN the panel says how many devices it reached
    expect(await screen.findByText(text)).toBeInTheDocument();
  });

  it("says that the babyphone does not answer", async () => {
    // GIVEN a babyphone that cannot be reached
    renderEnabled(() => {
      throw new TypeError("Failed to fetch");
    });

    // WHEN the parent taps "Envoyer un test"
    fireEvent.click(screen.getByRole("button", { name: "Envoyer un test" }));

    // THEN the panel says so
    expect(await screen.findByRole("alert")).toHaveTextContent("Le babyphone ne répond pas.");
  });

  it("says what the babyphone refuses", async () => {
    // GIVEN a babyphone that refuses (an `ErrorOut` with a known code)
    renderEnabled({ status: 409, body: { detail: "Maintenance.", code: "maintenance" } });

    // WHEN the parent taps "Envoyer un test"
    fireEvent.click(screen.getByRole("button", { name: "Envoyer un test" }));

    // THEN the panel gives the sentence of that code
    expect(await screen.findByRole("alert")).toHaveTextContent("Le babyphone est en maintenance.");
  });

  it("says a failure it has no word for", async () => {
    // GIVEN a babyphone that fails with something that is not a refusal
    renderEnabled({ status: 500, body: { oops: true } });

    // WHEN the parent taps "Envoyer un test"
    fireEvent.click(screen.getByRole("button", { name: "Envoyer un test" }));

    // THEN the panel says the test did not go
    expect(await screen.findByRole("alert")).toHaveTextContent("Le test n'a pas pu être envoyé. Réessaie.");
  });
});
