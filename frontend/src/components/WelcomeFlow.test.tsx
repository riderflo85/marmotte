import { QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { captureInstallPrompt } from "../device/install.ts";
import { getDeviceName, isSubscribed, isWelcomeDone, setDeviceName } from "../device/identity.ts";
import type { Platform } from "../device/platform.ts";
import { useFakeApi } from "../test/fakeApi.ts";
import { makeFakePush, type FakePushOptions, pushRoutes, VAPID_KEY } from "../test/fakePush.ts";
import { WelcomeFlow } from "./WelcomeFlow.tsx";

const IPHONE_IN_SAFARI: Platform = { kind: "iphone", installed: false, iosNotInstalled: true };
const IPHONE_INSTALLED: Platform = { kind: "iphone", installed: true, iosNotInstalled: false };
const DESKTOP: Platform = { kind: "desktop", installed: false, iosNotInstalled: false };

/**
 * Renders the first launch on `platform` (a desktop in a tab by default), and gives the end callback. The babyphone
 * answers `routes` (one that knows its key and registers the phone 7 by default): the notifications step preloads the key.
 */
function renderFlow(
  platform: Platform = DESKTOP,
  options: FakePushOptions = {},
  routes: Parameters<typeof useFakeApi>[0] = pushRoutes(),
) {
  // eslint-disable-next-line react-hooks/rules-of-hooks -- test helper, not a hook
  useFakeApi(routes);
  const push = makeFakePush(options);
  const onDone = vi.fn();
  render(
    <QueryClientProvider client={push.queryClient}>
      <WelcomeFlow onDone={onDone} platform={platform} env={push.env} />
    </QueryClientProvider>,
  );
  return { ...push, onDone };
}

/** The field of the name of the device. */
function nameField(): HTMLInputElement {
  return screen.getByLabelText("Nom de l'appareil");
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("WelcomeFlow", () => {
  it("iPhone not installed shows the Safari guide and lets go on", () => {
    // GIVEN an iPhone, in Safari, without installation
    renderFlow(IPHONE_IN_SAFARI);

    // THEN the guide of the installation shows: the share button, then "Sur l'écran d'accueil"
    expect(screen.getByRole("heading", { name: "Installer Marmotte" })).toBeInTheDocument();
    expect(screen.getByText(/bouton Partager/)).toBeInTheDocument();
    expect(screen.getByText(/« Sur l'écran d'accueil »/)).toBeInTheDocument();
    expect(screen.getByText(/Ouvrir comme app web/)).toBeInTheDocument();
    // AND it says that without the installation the notifications will not work
    expect(screen.getByText(/sans installation, les notifications ne marcheront pas/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Installer" })).not.toBeInTheDocument();

    // WHEN the parent goes on without installing
    fireEvent.click(screen.getByRole("button", { name: "Continuer sans installer" }));

    // THEN the next step is the name
    expect(screen.getByRole("heading", { name: "Le nom de cet appareil" })).toBeInTheDocument();
  });

  it("installed skips the install step", () => {
    // GIVEN an iPhone that runs as an installed app
    renderFlow(IPHONE_INSTALLED);

    // THEN the flow starts at the name, with one step less
    expect(screen.getByRole("heading", { name: "Le nom de cet appareil" })).toBeInTheDocument();
    expect(screen.getByText("Étape 1 sur 2")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Continuer sans installer" })).not.toBeInTheDocument();
  });

  it("an app that is not installed counts three steps", () => {
    // GIVEN a desktop browser in a tab
    renderFlow(DESKTOP);

    // THEN the first of three steps shows
    expect(screen.getByText("Étape 1 sur 3")).toBeInTheDocument();
  });

  it("name is prefilled and limited to 40", () => {
    // GIVEN an Android phone that runs as an installed app
    renderFlow({ kind: "android", installed: true, iosNotInstalled: false });

    // THEN the name is proposed from the device, and the field takes 40 characters at most
    expect(nameField()).toHaveValue("Android");
    expect(nameField()).toHaveAttribute("maxlength", "40");

    // WHEN a longer name is typed (or pasted)
    fireEvent.change(nameField(), { target: { value: "x".repeat(50) } });

    // THEN only 40 characters are kept
    expect(nameField()).toHaveValue("x".repeat(40));
  });

  it("starts at the notifications when the device already has a name, whatever the platform", () => {
    // GIVEN a parent who confirmed the name before the page reloaded (the device kept it)
    const push = makeFakePush();
    setDeviceName(localStorage, "Chambre");

    // WHEN the first launch shows, on an app in a tab then on an installed one
    for (const platform of [DESKTOP, IPHONE_INSTALLED]) {
      const { unmount } = render(
        <QueryClientProvider client={push.queryClient}>
          <WelcomeFlow onDone={vi.fn()} platform={platform} env={push.env} />
        </QueryClientProvider>,
      );

      // THEN it resumes at the notifications: the name and the installation are not asked again
      expect(screen.getByRole("heading", { name: "Les notifications" })).toBeInTheDocument();
      expect(screen.queryByLabelText("Nom de l'appareil")).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Continuer sans installer" })).not.toBeInTheDocument();
      // AND the last step is the one that counts
      expect(screen.getByText(platform.installed ? "Étape 2 sur 2" : "Étape 3 sur 3")).toBeInTheDocument();
      unmount();
    }
  });

  it("registers a device that already has a name", async () => {
    // GIVEN a babyphone that records the registration, and a device that kept the name "Chambre"
    let body: unknown;
    useFakeApi({
      ...pushRoutes(),
      "POST /api/notifications/subscriptions": async (request) => {
        body = await request.json();
        return Response.json({ phone_id: 4, receives_alerts: true }, { status: 201 });
      },
    });
    const push = makeFakePush();
    setDeviceName(localStorage, "Chambre");
    render(
      <QueryClientProvider client={push.queryClient}>
        <WelcomeFlow onDone={vi.fn()} platform={IPHONE_INSTALLED} env={push.env} />
      </QueryClientProvider>,
    );

    // WHEN the parent taps "Activer" on the step where the reload left them
    fireEvent.click(screen.getByRole("button", { name: "Activer" }));

    // THEN the subscription is registered without the name, which the device keeps for itself
    expect(await screen.findByRole("button", { name: "Envoyer un test" })).toBeInTheDocument();
    expect(body).not.toHaveProperty("name");
    expect(getDeviceName(localStorage)).toBe("Chambre");
  });

  it("comes back to the notifications after a reload, once the name was confirmed", () => {
    // GIVEN a parent who confirmed the name on the step of the name
    useFakeApi(pushRoutes());
    const push = makeFakePush();
    const flow = (
      <QueryClientProvider client={push.queryClient}>
        <WelcomeFlow onDone={vi.fn()} platform={IPHONE_INSTALLED} env={push.env} />
      </QueryClientProvider>
    );
    const first = render(flow);
    fireEvent.change(nameField(), { target: { value: "Salon" } });
    fireEvent.click(screen.getByRole("button", { name: "Continuer" }));

    // WHEN the page reloads (a notification opened its address): the flow is rendered anew, on the same storage
    first.unmount();
    render(flow);

    // THEN the parent is back at the notifications, not at the name
    expect(screen.getByRole("heading", { name: "Les notifications" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Nom de l'appareil")).not.toBeInTheDocument();
  });

  it("starts at the first step when the device has no name, or a name that is only spaces", () => {
    // GIVEN a device that kept nothing, then one whose name is blank
    const push = makeFakePush();
    for (const kept of [null, "   "]) {
      localStorage.clear();
      if (kept !== null) {
        setDeviceName(localStorage, kept);
      }

      // WHEN the first launch shows, installed
      const { unmount } = render(
        <QueryClientProvider client={push.queryClient}>
          <WelcomeFlow onDone={vi.fn()} platform={IPHONE_INSTALLED} env={push.env} />
        </QueryClientProvider>,
      );

      // THEN it starts at the name, which is the proposed one
      expect(screen.getByRole("heading", { name: "Le nom de cet appareil" })).toBeInTheDocument();
      expect(nameField()).toHaveValue("iPhone");
      unmount();
    }
  });

  it("will not go on with an empty name", () => {
    // GIVEN the step of the name
    renderFlow(IPHONE_INSTALLED);

    // WHEN the name is emptied, or only spaces
    fireEvent.change(nameField(), { target: { value: "   " } });

    // THEN there is nothing to continue with
    expect(screen.getByRole("button", { name: "Continuer" })).toBeDisabled();
  });

  it("keeps the name trimmed when it goes on", () => {
    // GIVEN a name with spaces around it
    renderFlow(IPHONE_INSTALLED);
    fireEvent.change(nameField(), { target: { value: "  Salon  " } });

    // WHEN the parent continues
    fireEvent.click(screen.getByRole("button", { name: "Continuer" }));

    // THEN the device keeps the name without them, and the notifications step shows
    expect(getDeviceName(localStorage)).toBe("Salon");
    expect(screen.getByRole("heading", { name: "Les notifications" })).toBeInTheDocument();
  });

  it("later finishes without subscribing", () => {
    // GIVEN the step of the notifications
    const { onDone, notification, subscribe } = renderFlow(IPHONE_INSTALLED);
    fireEvent.click(screen.getByRole("button", { name: "Continuer" }));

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
    fireEvent.click(screen.getByRole("button", { name: "Continuer" }));

    // THEN it says what they are for, and gives the advice for « Ne pas déranger » and « Concentration »
    expect(screen.getByText(/pleurs/)).toBeInTheDocument();
    expect(screen.getByText(/« Ne pas déranger »/)).toBeInTheDocument();
    expect(screen.getByText(/« Concentration »/)).toBeInTheDocument();
    // AND "Activer" is there, with "Plus tard" and no "Envoyer un test" before the activation
    expect(screen.getByRole("button", { name: "Activer" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Envoyer un test" })).not.toBeInTheDocument();
  });

  it("keeps the name that was chosen, enables the notifications, then finishes", async () => {
    // GIVEN a babyphone that records the registration, and an installed phone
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
    fireEvent.change(nameField(), { target: { value: "Salon" } });
    fireEvent.click(screen.getByRole("button", { name: "Continuer" }));

    // WHEN the parent taps "Activer"
    fireEvent.click(screen.getByRole("button", { name: "Activer" }));

    // THEN the permission is asked in the tap itself
    expect(notification.requestPermission).toHaveBeenCalledTimes(1);
    // AND once the babyphone answered, the notifications are on: the test can be sent, and the flow can end
    expect(await screen.findByRole("button", { name: "Envoyer un test" })).toBeInTheDocument();
    expect(body).not.toHaveProperty("name");
    expect(getDeviceName(localStorage)).toBe("Salon");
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
    fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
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
    renderFlow(
      IPHONE_INSTALLED,
      {},
      {
        ...pushRoutes(),
        "GET /api/notifications/vapid-key": () => {
          keys += 1;
          return Response.json({ public_key: VAPID_KEY });
        },
      },
    );

    // WHEN a moment goes by on the step of the name
    await act(async () => {});

    // THEN nothing was asked for
    expect(keys).toBe(0);

    // WHEN the notifications step shows
    fireEvent.click(screen.getByRole("button", { name: "Continuer" }));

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
    fireEvent.click(screen.getByRole("button", { name: "Continuer" }));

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
    useFakeApi(pushRoutes());
    const push = makeFakePush();
    const onDone = vi.fn();
    render(
      <QueryClientProvider client={push.queryClient}>
        <WelcomeFlow onDone={onDone} platform={IPHONE_INSTALLED} env={{ ...push.env, storage: null }} />
      </QueryClientProvider>,
    );

    // WHEN the parent goes through the flow
    fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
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
    renderFlow(DESKTOP);

    // THEN "Installer" is there, next to "Continuer sans installer"
    expect(screen.getByRole("button", { name: "Continuer sans installer" })).toBeInTheDocument();

    // WHEN the parent taps it
    fireEvent.click(screen.getByRole("button", { name: "Installer" }));

    // THEN the browser asked, and the flow goes on to the name
    expect(prompt).toHaveBeenCalledTimes(1);
    expect(await screen.findByRole("heading", { name: "Le nom de cet appareil" })).toBeInTheDocument();
  });
});
