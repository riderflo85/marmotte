import { QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { captureInstallPrompt } from "../device/install.ts";
import { clearSubscribed, getDeviceName, isSubscribed, isWelcomeDone, setPaired } from "../device/identity.ts";
import { notifyNotificationsChanged } from "../device/notificationsChange.ts";
import type { Platform } from "../device/platform.ts";
import { PairingStore } from "../state/pairing.ts";
import { fakePairingApi } from "../test/fakePairing.ts";
import { makeFakePush, type FakePushOptions, pushRoutes, VAPID_KEY } from "../test/fakePush.ts";
import { WelcomeFlow } from "./WelcomeFlow.tsx";

const IPHONE_IN_SAFARI: Platform = { kind: "iphone", installed: false, iosNotInstalled: true };
const IPHONE_INSTALLED: Platform = { kind: "iphone", installed: true, iosNotInstalled: false };
const DESKTOP: Platform = { kind: "desktop", installed: false, iosNotInstalled: false };

const PAIRING_ROUTES = { "GET /api/pairing": { body: { nest_exists: true, setup_open: false } } };

/** A babyphone that knows this device and its notifications. */
function useFakeAnswers(): void {
  fakePairingApi(pushRoutes());
}

/**
 * Renders the first launch on `platform` (a desktop in a tab by default) on a device that is `paired` or not, and gives
 * the end callback and the pairing. The babyphone answers `routes`.
 */
function renderFlow(
  platform: Platform = DESKTOP,
  options: FakePushOptions & { paired?: boolean } = {},
  routes: Parameters<typeof fakePairingApi>[0] = pushRoutes(),
) {
  fakePairingApi({ ...PAIRING_ROUTES, ...routes });
  const push = makeFakePush(options);
  const store = new PairingStore(localStorage);
  if (options.paired !== false) {
    store.markPaired();
  } else {
    store.markUnpaired();
  }
  const onDone = vi.fn();
  const view = render(
    <QueryClientProvider client={push.queryClient}>
      <WelcomeFlow onDone={onDone} platform={platform} env={push.env} store={store} />
    </QueryClientProvider>,
  );
  return { ...push, onDone, store, view };
}

/** Joins the nest, the babyphone saying whether this device takes the place of a recipient. */
async function join(receivesAlerts = false, platform: Platform = IPHONE_INSTALLED) {
  const flow = renderFlow(
    platform,
    { paired: false },
    {
      ...pushRoutes(),
      "POST /api/pairing/join": { status: 201, body: { phone_id: 2, receives_alerts: receivesAlerts } },
    },
  );
  await screen.findByRole("heading", { name: "Rejoindre le nid" });
  for (const [label, value] of [
    ["Nom du nid", "Test burrow"],
    ["Code de sécurité", "code secret"],
    ["Code d'invitation", "ABC234"],
    ["Nom de l'appareil", "  Salon  "],
  ]) {
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  }
  fireEvent.click(screen.getByRole("button", { name: "Rejoindre" }));
  await screen.findByRole("heading", { name: "Les notifications" });
  return flow;
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("WelcomeFlow", () => {
  it("iPhone not installed shows the Safari guide and lets go on", async () => {
    // GIVEN an iPhone, in Safari, without installation
    renderFlow(IPHONE_IN_SAFARI, { paired: false });

    // THEN the guide of the installation shows: the share button, then "Sur l'écran d'accueil"
    expect(screen.getByRole("heading", { name: "Installer Marmotte" })).toHaveFocus();
    expect(screen.getByText(/bouton Partager/)).toBeInTheDocument();
    expect(screen.getByText(/« Sur l'écran d'accueil »/)).toBeInTheDocument();
    expect(screen.getByText(/Ouvrir comme app web/)).toBeInTheDocument();
    // AND it says that without the installation the notifications will not work
    expect(screen.getByText(/sans installation, les notifications ne marcheront pas/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Installer" })).not.toBeInTheDocument();
    expect(screen.getByText("Étape 1 sur 3")).toBeInTheDocument();

    // WHEN the parent goes on without installing
    fireEvent.click(screen.getByRole("button", { name: "Continuer sans installer" }));

    // THEN the next step is the pairing
    expect(await screen.findByRole("heading", { name: "Rejoindre le nid" })).toBeInTheDocument();
    expect(screen.getByText("Étape 2 sur 3")).toBeInTheDocument();
  });

  it("an unpaired installed app starts at the pairing, with no way to finish", async () => {
    // GIVEN
    renderFlow(IPHONE_INSTALLED, { paired: false });

    // THEN
    await screen.findByRole("heading", { name: "Rejoindre le nid" });
    expect(screen.getByText("Étape 1 sur 2")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Plus tard" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Terminer" })).not.toBeInTheDocument();
  });

  it("goes back to the installation when it must come first", async () => {
    // GIVEN no nest, on an iPhone in Safari
    renderFlow(
      IPHONE_IN_SAFARI,
      { paired: false },
      { "GET /api/pairing": { body: { nest_exists: false, setup_open: false } } },
    );
    fireEvent.click(screen.getByRole("button", { name: "Continuer sans installer" }));

    // WHEN
    fireEvent.click(await screen.findByRole("button", { name: "Revenir à l'installation" }));

    // THEN
    expect(screen.getByRole("heading", { name: "Installer Marmotte" })).toHaveFocus();
  });

  it("a paired device resumes at the notifications after a reload", () => {
    // GIVEN a device paired before, the babyphone not heard yet
    useFakeAnswers();
    setPaired(localStorage);
    for (const platform of [DESKTOP, IPHONE_INSTALLED]) {
      const push = makeFakePush();
      setPaired(localStorage);

      // WHEN
      const { unmount } = render(
        <QueryClientProvider client={push.queryClient}>
          <WelcomeFlow onDone={vi.fn()} platform={platform} env={push.env} store={new PairingStore(localStorage)} />
        </QueryClientProvider>,
      );

      // THEN
      expect(screen.getByRole("heading", { name: "Les notifications" })).toBeInTheDocument();
      expect(screen.getByText(platform.installed ? "Étape 2 sur 2" : "Étape 3 sur 3")).toBeInTheDocument();
      unmount();
    }
  });

  it("a removal learnt while on the notifications goes back to the pairing", async () => {
    // GIVEN the step of the notifications
    const { store } = renderFlow(IPHONE_INSTALLED);

    // WHEN
    act(() => store.markUnpaired());

    // THEN
    expect(await screen.findByRole("heading", { name: "Rejoindre le nid" })).toBeInTheDocument();
  });

  it("a device removed then paired again is offered « Plus tard », not « Terminer »", async () => {
    // GIVEN the notifications on, on this step
    const { store } = renderFlow(IPHONE_INSTALLED);
    fireEvent.click(screen.getByRole("button", { name: "Activer" }));
    await screen.findByRole("button", { name: "Terminer" });

    // WHEN the device is removed (which forgets its subscription), then paired again
    act(() => {
      store.markUnpaired();
      clearSubscribed(localStorage);
      notifyNotificationsChanged();
    });
    act(() => store.markPaired());

    // THEN
    expect(screen.getByRole("button", { name: "Plus tard" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Terminer" })).not.toBeInTheDocument();
  });

  it("joining pairs the device, keeps its name and goes to the notifications", async () => {
    // GIVEN, WHEN
    const { store } = await join();

    // THEN
    expect(store.snapshot()).toBe("paired");
    expect(getDeviceName(localStorage)).toBe("Salon");
    expect(screen.queryByText(/L'appareil remplacé/)).not.toBeInTheDocument();
  });

  it("says that the replaced device received the alerts", async () => {
    // GIVEN, WHEN
    await join(true);

    // THEN
    expect(
      screen.getByText("L'appareil remplacé recevait les alertes. Active les notifications pour les recevoir ici."),
    ).toBeInTheDocument();
  });

  it("reminds of the security code after a creation, then goes on", async () => {
    // GIVEN no nest
    const { store } = renderFlow(
      IPHONE_INSTALLED,
      { paired: false },
      {
        ...pushRoutes(),
        "GET /api/pairing": { body: { nest_exists: false, setup_open: false } },
        "POST /api/pairing/nest": { status: 201, body: { phone_id: 1, receives_alerts: false } },
      },
    );
    await screen.findByRole("heading", { name: "Créer le nid" });
    for (const [label, value] of [
      ["Code de l'étiquette", "ABCDEFGHJK"],
      ["Nom du nid", "Test burrow"],
      ["Code de sécurité", "code secret"],
      ["Code de sécurité, encore une fois", "code secret"],
      ["Ton prénom", "Parent A"],
    ]) {
      fireEvent.change(screen.getByLabelText(label), { target: { value } });
    }

    // WHEN
    fireEvent.click(screen.getByRole("button", { name: "Créer" }));

    // THEN the device is paired, and the reminder shows before the notifications
    await waitFor(() => expect(screen.getByRole("heading", { name: "Note le code de sécurité" })).toHaveFocus());
    expect(store.snapshot()).toBe("paired");
    expect(screen.getByText(/deuxième appareil/)).toBeInTheDocument();
    expect(screen.queryByText("code secret")).not.toBeInTheDocument();

    // WHEN
    fireEvent.click(screen.getByRole("button", { name: "J'ai noté le code" }));

    // THEN
    expect(screen.getByRole("heading", { name: "Les notifications" })).toHaveFocus();
  });

  it("later finishes without subscribing", () => {
    // GIVEN the step of the notifications
    const { onDone, notification, subscribe } = renderFlow(IPHONE_INSTALLED);

    // WHEN the parent says "Plus tard"
    fireEvent.click(screen.getByRole("button", { name: "Plus tard" }));

    // THEN the first launch is over, and nobody was asked or subscribed
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(isWelcomeDone(localStorage)).toBe(true);
    expect(notification.requestPermission).not.toHaveBeenCalled();
    expect(subscribe).not.toHaveBeenCalled();
    expect(isSubscribed(localStorage)).toBe(false);
  });

  it("the notifications step says what they are for, and what to do against Do Not Disturb", () => {
    // GIVEN the step of the notifications
    renderFlow(IPHONE_INSTALLED);

    // THEN it says what they are for, and gives the advice for « Ne pas déranger » and « Concentration »
    expect(screen.getByText(/pleurs/)).toBeInTheDocument();
    expect(screen.getByText(/« Ne pas déranger »/)).toBeInTheDocument();
    expect(screen.getByText(/« Concentration »/)).toBeInTheDocument();
    // AND "Activer" is there, with "Plus tard" and no "Envoyer un test" before the activation
    expect(screen.getByRole("button", { name: "Activer" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Envoyer un test" })).not.toBeInTheDocument();
  });

  it("enables the notifications, then finishes", async () => {
    // GIVEN a babyphone that records the registration, and a paired phone
    let body: unknown;
    const { onDone, notification } = renderFlow(
      IPHONE_INSTALLED,
      {},
      {
        ...pushRoutes(),
        "POST /api/notifications/subscriptions": async (request) => {
          body = await request.json();
          return Response.json({ phone_id: 4, receives_alerts: true }, { status: 201 });
        },
      },
    );

    // WHEN the parent taps "Activer"
    fireEvent.click(screen.getByRole("button", { name: "Activer" }));

    // THEN the permission is asked in the tap itself
    expect(notification.requestPermission).toHaveBeenCalledTimes(1);
    // AND once the babyphone answered, the notifications are on: the test can be sent, and the flow can end
    expect(await screen.findByRole("button", { name: "Envoyer un test" })).toBeInTheDocument();
    expect(body).not.toHaveProperty("name");
    expect(isSubscribed(localStorage)).toBe(true);
    expect(screen.queryByRole("button", { name: "Plus tard" })).not.toBeInTheDocument();

    // WHEN the parent finishes
    fireEvent.click(screen.getByRole("button", { name: "Terminer" }));

    // THEN the first launch is over
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(isWelcomeDone(localStorage)).toBe(true);
  });

  it("a refused permission does not block the end", async () => {
    // GIVEN a parent who refuses the notifications
    const { onDone } = renderFlow(IPHONE_INSTALLED, { answer: "denied" });
    fireEvent.click(screen.getByRole("button", { name: "Activer" }));

    // WHEN the explanation shows, and the parent goes on
    expect(await screen.findByText(/pas autorisées pour Marmotte/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Plus tard" }));

    // THEN the flow ends all the same
    expect(onDone).toHaveBeenCalledTimes(1);
  });

  it("preloads the key of the babyphone when the notifications step shows, not before", async () => {
    // GIVEN a babyphone that counts how many times its key is asked for
    let keys = 0;
    const { store } = renderFlow(
      IPHONE_INSTALLED,
      { paired: false },
      {
        ...pushRoutes(),
        "GET /api/notifications/vapid-key": () => {
          keys += 1;
          return Response.json({ public_key: VAPID_KEY });
        },
      },
    );

    // WHEN a moment goes by on the step of the pairing
    await screen.findByRole("heading", { name: "Rejoindre le nid" });

    // THEN nothing was asked for
    expect(keys).toBe(0);

    // WHEN the notifications step shows
    act(() => store.markPaired());

    // THEN the key is asked for, once, before any tap
    await waitFor(() => expect(keys).toBe(1));
  });

  it("a failure of the babyphone is told, and does not block the end", async () => {
    // GIVEN a babyphone that fails to register the device (a 503), and the step of the notifications
    const { onDone } = renderFlow(
      IPHONE_INSTALLED,
      {},
      { ...pushRoutes(), "POST /api/notifications/subscriptions": { status: 503, body: { detail: "No.", code: "x" } } },
    );

    // WHEN the parent taps "Activer"
    fireEvent.click(screen.getByRole("button", { name: "Activer" }));

    // THEN the flow says that the babyphone could not register the device, and "Plus tard" is still there
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Le babyphone n'a pas pu enregistrer cet appareil. Réessaie dans un instant.",
    );
    fireEvent.click(screen.getByRole("button", { name: "Plus tard" }));
    expect(onDone).toHaveBeenCalledTimes(1);
  });

  it("goes on without a storage", () => {
    // GIVEN a browser that refuses the storage
    useFakeAnswers();
    const push = makeFakePush();
    const store = new PairingStore(null);
    store.markPaired();
    const onDone = vi.fn();
    render(
      <QueryClientProvider client={push.queryClient}>
        <WelcomeFlow onDone={onDone} platform={IPHONE_INSTALLED} env={{ ...push.env, storage: null }} store={store} />
      </QueryClientProvider>,
    );

    // WHEN
    fireEvent.click(screen.getByRole("button", { name: "Plus tard" }));

    // THEN it ends, and nothing was kept
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(isWelcomeDone(localStorage)).toBe(false);
  });

  // The install offer is kept by `device/install.ts` for the whole page: this test comes last, and uses it up.
  it("offers Installer when the browser proposes the installation", async () => {
    // GIVEN a browser that offered the installation before the screen opened
    const target = new EventTarget();
    captureInstallPrompt(target);
    const prompt = vi.fn<() => Promise<void>>().mockResolvedValue();
    target.dispatchEvent(
      Object.assign(new Event("beforeinstallprompt", { cancelable: true }), {
        prompt,
        userChoice: Promise.resolve({ outcome: "accepted", platform: "web" }),
      }),
    );
    renderFlow(DESKTOP, { paired: false });

    // THEN "Installer" is there, next to "Continuer sans installer"
    expect(screen.getByRole("button", { name: "Continuer sans installer" })).toBeInTheDocument();

    // WHEN the parent taps it
    fireEvent.click(screen.getByRole("button", { name: "Installer" }));

    // THEN the browser asked, and the flow goes on to the pairing
    expect(prompt).toHaveBeenCalledTimes(1);
    expect(await screen.findByRole("heading", { name: "Rejoindre le nid" })).toBeInTheDocument();
  });
});
