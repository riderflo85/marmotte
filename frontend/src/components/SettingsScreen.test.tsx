import { QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { PreferencesOut, StateOut } from "../api/generated";
import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { getDeviceName, setDeviceName, setPhoneId } from "../device/identity.ts";
import { captureInstallPrompt } from "../device/install.ts";
import type { Platform } from "../device/platform.ts";
import { type FakeRoute, useFakeApi } from "../test/fakeApi.ts";
import { fakeSubscription, makeFakePush, type FakePushOptions, pushRoutes } from "../test/fakePush.ts";
import { renderAppWithState } from "../test/renderAppWithState.tsx";
import { makePreferences, makeState } from "../test/stateFixture.ts";
import { NotificationsReminder } from "./NotificationsReminder.tsx";
import { SettingsScreen } from "./SettingsScreen.tsx";

const DESKTOP: Platform = { kind: "desktop", installed: false, iosNotInstalled: false };

/** The link of the reminder of the notifications (the shell has it on the state; here it sits by the settings). */
const REMINDER_LINK = "Les activer dans les réglages";

/**
 * A babyphone that keeps its settings: it answers `GET /api/preferences` with them, applies each `PATCH` to them and
 * answers with the result. `patches` lists the bodies of the `PATCH`, `reads` counts the `GET`.
 */
function fakePreferences(initial: PreferencesOut) {
  let current = initial;
  const patches: unknown[] = [];
  let reads = 0;
  const routes: Record<string, FakeRoute> = {
    "GET /api/preferences": () => {
      reads += 1;
      return Response.json(current);
    },
    "PATCH /api/preferences": async (request) => {
      const body = (await request.json()) as Partial<PreferencesOut>;
      patches.push(body);
      current = { ...current, ...body };
      return Response.json(current);
    },
  };
  return { routes, patches, reads: () => reads };
}

/**
 * Renders the app on the settings (a phone: the notifications of jsdom are not supported, which the panel says), with the
 * state in the cache and a babyphone that keeps its settings (`babyphone`); `routes` is what it answers besides.
 */
async function renderSettings(
  options: { state?: StateOut | null; preferences?: PreferencesOut; routes?: Record<string, FakeRoute> } = {},
) {
  const babyphone = fakePreferences(options.preferences ?? makePreferences());
  const rendered = await renderAppWithState(options.state === undefined ? makeState() : options.state, {
    path: "/settings",
    routes: { ...babyphone.routes, ...options.routes },
  });
  await screen.findByRole("heading", { level: 1, name: "Réglages" });
  return { ...rendered, babyphone };
}

/**
 * Renders the settings next to the reminder of the notifications, on a desktop whose browser can do Web Push (`push`),
 * with a babyphone that keeps its settings and registers the devices (`pushRoutes`). `routes` is what it answers
 * besides, and may replace those.
 */
async function renderWithPush(
  push: ReturnType<typeof makeFakePush>,
  options: { state?: StateOut; routes?: Record<string, FakeRoute> } = {},
) {
  const babyphone = fakePreferences(makePreferences());
  // eslint-disable-next-line react-hooks/rules-of-hooks -- test helper, not a hook
  useFakeApi({ ...babyphone.routes, ...pushRoutes(), ...options.routes });
  // The address of the client is part of the key of the state in the cache: the fake API comes first.
  push.queryClient.setQueryData(getStateQueryKey(), options.state ?? makeState());
  const root = createRootRoute({
    component: () => (
      <>
        <NotificationsReminder env={push.env} />
        <SettingsScreen env={push.env} platform={DESKTOP} />
      </>
    ),
  });
  const settings = createRoute({ getParentRoute: () => root, path: "/settings", component: () => null });
  const router = createRouter({
    routeTree: root.addChildren([settings]),
    history: createMemoryHistory({ initialEntries: ["/settings"] }),
  });
  await router.load();
  render(
    <QueryClientProvider client={push.queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  await screen.findByRole("heading", { level: 1, name: "Réglages" });
  return { babyphone };
}

/** A browser that can do Web Push, whose permission is granted (the babyphone knows this device as the phone 7). */
function enabledDevice(options: FakePushOptions = {}) {
  const push = makeFakePush({ permission: "granted", existing: fakeSubscription(), ...options });
  setPhoneId(localStorage, 7);
  return push;
}

/** The parent presses a button or flips a switch (the requests need a turn to move). */
async function press(element: HTMLElement): Promise<void> {
  await act(async () => {
    fireEvent.click(element);
    // Query tells its observers on the next turn of the event loop: the state it gives is on the screen after it.
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

/** The parent types `text` in the field. */
function type(field: HTMLElement, text: string): void {
  fireEvent.change(field, { target: { value: text } });
}

/** The fields of the settings of the babyphone, once the settings have been read. */
async function settingsFields() {
  await screen.findByRole("radio", { name: "Moyenne" });
  return {
    pause: screen.getByLabelText<HTMLInputElement>(/Pause anti-rafale/),
    countdown: screen.getByLabelText<HTMLInputElement>(/Durée du compte à rebours/),
    camera: screen.getByRole<HTMLInputElement>("switch", { name: "Caméra à la demande" }),
  };
}

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("SettingsScreen, the settings of the babyphone", () => {
  it("shows the settings of the babyphone", async () => {
    // GIVEN a babyphone whose sensitivity is medium, with a pause of 90 s and a countdown of 45 s, the camera always on
    await renderSettings({ preferences: makePreferences({ anti_burst_pause_s: 90, camera_on_demand: false }) });

    // THEN each setting shows its value
    const { pause, countdown, camera } = await settingsFields();
    expect(screen.getByRole("radio", { name: "Basse" })).not.toBeChecked();
    expect(screen.getByRole("radio", { name: "Moyenne" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Haute" })).not.toBeChecked();
    expect(pause).toHaveValue(90);
    expect(countdown).toHaveValue(45);
    expect(camera).not.toBeChecked();
  });

  it("says that it is loading, then shows nothing of another setting", async () => {
    // GIVEN a babyphone that has not answered the settings yet
    await renderSettings({ routes: { "GET /api/preferences": () => new Promise<Response>(() => {}) } });

    // THEN the screen says so, and has no field to change yet
    expect(screen.getByText("Chargement des réglages…")).toBeInTheDocument();
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
  });

  it("a change patches and reloads the settings", async () => {
    // GIVEN the settings of the babyphone
    const { babyphone } = await renderSettings();
    await settingsFields();
    expect(babyphone.reads()).toBe(1);

    // WHEN the parent chooses the high sensitivity
    await press(screen.getByRole("radio", { name: "Haute" }));

    // THEN only that setting is sent
    await waitFor(() => expect(babyphone.patches).toEqual([{ sensitivity: "high" }]));
    // AND the settings are read again, and show the new value
    await waitFor(() => expect(babyphone.reads()).toBe(2));
    await waitFor(() => expect(screen.getByRole("radio", { name: "Haute" })).toBeChecked());
    expect(screen.getByRole("radio", { name: "Moyenne" })).not.toBeChecked();
  });

  it("a number is saved on its own, with its own button", async () => {
    // GIVEN the settings of the babyphone, and a pause that the parent changes
    const { babyphone } = await renderSettings();
    const { pause, countdown } = await settingsFields();
    const save = screen.getByRole("button", { name: "Enregistrer la pause" });
    expect(save).toBeDisabled();
    type(pause, "300");
    expect(save).toBeEnabled();

    // WHEN the parent saves it
    await press(save);

    // THEN only the pause is sent, and the babyphone says it has it
    await waitFor(() => expect(babyphone.patches).toEqual([{ anti_burst_pause_s: 300 }]));
    expect(await screen.findByText("Enregistré.")).toBeInTheDocument();
    await waitFor(() => expect(babyphone.reads()).toBe(2));
    // AND the field shows the setting again, which is what was saved, and the other number was left alone
    expect(pause).toHaveValue(300);
    expect(save).toBeDisabled();
    expect(countdown).toHaveValue(45);
  });

  it("the countdown is saved as it is typed", async () => {
    // GIVEN the settings of the babyphone
    const { babyphone } = await renderSettings();
    const { countdown } = await settingsFields();

    // WHEN the parent types a countdown of 20 s and saves it
    type(countdown, "20");
    await press(screen.getByRole("button", { name: "Enregistrer la durée" }));

    // THEN the babyphone is sent 20
    await waitFor(() => expect(babyphone.patches).toEqual([{ countdown_s: 20 }]));
  });

  it.each([
    ["Pause anti-rafale", "Enregistrer la pause", "29", "de 30 à 600 s"],
    ["Pause anti-rafale", "Enregistrer la pause", "601", "de 30 à 600 s"],
    ["Pause anti-rafale", "Enregistrer la pause", "12.5", "de 30 à 600 s"],
    ["Pause anti-rafale", "Enregistrer la pause", "", "de 30 à 600 s"],
    ["Durée du compte à rebours", "Enregistrer la durée", "4", "de 5 à 300 s"],
    ["Durée du compte à rebours", "Enregistrer la durée", "301", "de 5 à 300 s"],
    ["Durée du compte à rebours", "Enregistrer la durée", "-20", "de 5 à 300 s"],
  ])("values out of bounds are refused before sending: %s %j", async (label, saveName, value, bounds) => {
    // GIVEN the settings of the babyphone
    const { babyphone } = await renderSettings();
    await settingsFields();
    const field = screen.getByLabelText(new RegExp(label));

    // WHEN the parent types a value that the babyphone would refuse
    type(field, value);

    // THEN the field is marked wrong, with a hint that says the bounds, and the save is greyed
    expect(field).toBeInvalid();
    expect(field).toHaveAccessibleDescription(`La valeur doit être un nombre entier de secondes, ${bounds}.`);
    const save = screen.getByRole("button", { name: saveName });
    expect(save).toBeDisabled();

    // AND pressing it sends nothing
    await press(save);
    expect(babyphone.patches).toEqual([]);
  });

  it.each([
    ["Pause anti-rafale", "Enregistrer la pause", 30, { anti_burst_pause_s: 30 }],
    ["Pause anti-rafale", "Enregistrer la pause", 600, { anti_burst_pause_s: 600 }],
    ["Durée du compte à rebours", "Enregistrer la durée", 5, { countdown_s: 5 }],
    ["Durée du compte à rebours", "Enregistrer la durée", 300, { countdown_s: 300 }],
  ])("the exact limits are accepted: %s, %i s", async (label, saveName, seconds, body) => {
    // GIVEN the settings of the babyphone
    const { babyphone } = await renderSettings();
    await settingsFields();
    const field = screen.getByLabelText(new RegExp(label));

    // WHEN the parent types the lowest or the highest value the babyphone accepts
    type(field, String(seconds));

    // THEN it is not refused: no hint, and the save is free
    expect(field).toBeValid();
    expect(field).not.toHaveAccessibleDescription(/La valeur doit être/);
    const save = screen.getByRole("button", { name: saveName });
    expect(save).toBeEnabled();

    // AND it is sent as it is
    await press(save);
    await waitFor(() => expect(babyphone.patches).toEqual([body]));
  });

  it("the hint goes away when the value is right again", async () => {
    // GIVEN a pause that is out of the bounds
    await renderSettings();
    const { pause } = await settingsFields();
    type(pause, "700");
    expect(pause).toBeInvalid();

    // WHEN the parent types a right value
    type(pause, "600");

    // THEN the hint is gone, and the save is free
    expect(pause).toBeValid();
    expect(pause).not.toHaveAccessibleDescription(/La valeur doit être/);
    expect(screen.getByRole("button", { name: "Enregistrer la pause" })).toBeEnabled();
  });

  it("the camera on demand is a switch that saves at once", async () => {
    // GIVEN the settings of the babyphone, whose camera is always on
    const { babyphone } = await renderSettings();
    const { camera } = await settingsFields();

    // WHEN the parent turns the camera on demand on
    await press(camera);

    // THEN the babyphone is asked, and the switch follows the settings it gives back
    await waitFor(() => expect(babyphone.patches).toEqual([{ camera_on_demand: true }]));
    await waitFor(() => expect(camera).toBeChecked());
  });

  it("a change that fails says so and keeps the value of the babyphone", async () => {
    // GIVEN a babyphone that fails when it is asked to change a setting
    await renderSettings({ routes: { "PATCH /api/preferences": { status: 500, body: { detail: "Server error." } } } });
    await settingsFields();

    // WHEN the parent chooses the high sensitivity
    await press(screen.getByRole("radio", { name: "Haute" }));

    // THEN the screen says it, and the setting is still the one of the babyphone
    expect(await screen.findByRole("alert")).toHaveTextContent("Le réglage n'a pas pu être enregistré. Réessaie.");
    expect(screen.getByRole("radio", { name: "Moyenne" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Haute" })).not.toBeChecked();
  });

  it("a babyphone that does not answer is said when a number is saved", async () => {
    // GIVEN a babyphone that does not answer
    await renderSettings({
      routes: { "PATCH /api/preferences": () => Promise.reject(new TypeError("Failed to fetch")) },
    });
    const { pause } = await settingsFields();
    type(pause, "300");

    // WHEN the parent saves the pause
    await press(screen.getByRole("button", { name: "Enregistrer la pause" }));

    // THEN the screen says it, and what the parent typed is still there to be saved again
    expect(await screen.findByRole("alert")).toHaveTextContent("Le babyphone ne répond pas.");
    expect(pause).toHaveValue(300);
    expect(screen.getByRole("button", { name: "Enregistrer la pause" })).toBeEnabled();
  });

  it("settings that cannot be read are said, and asked again on request", async () => {
    // GIVEN a babyphone that fails to give its settings the first time
    let attempts = 0;
    await renderSettings({
      routes: {
        "GET /api/preferences": () => {
          attempts += 1;
          return attempts === 1
            ? Response.json({ detail: "Server error." }, { status: 500 })
            : Response.json(makePreferences());
        },
      },
    });

    // THEN the screen says that they could not be read, with no field
    expect(await screen.findByText("Les réglages du babyphone n'ont pas pu être lus.")).toBeInTheDocument();
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();

    // WHEN the parent asks again
    await press(screen.getByRole("button", { name: "Réessayer" }));

    // THEN the settings show
    expect(await screen.findByRole("radio", { name: "Moyenne" })).toBeChecked();
    expect(screen.queryByText("Les réglages du babyphone n'ont pas pu être lus.")).not.toBeInTheDocument();
  });
});

describe("SettingsScreen, this device", () => {
  it("proposes the name of the device, or the one it kept", async () => {
    // GIVEN a device that kept a name
    setDeviceName(localStorage, "Salon");

    // WHEN the settings show
    await renderSettings();

    // THEN the field has that name
    expect(screen.getByLabelText("Nom de l'appareil")).toHaveValue("Salon");
  });

  it("proposes the name of its kind when none was kept", async () => {
    // GIVEN a device that never kept a name (jsdom is a desktop)
    await renderSettings();

    // THEN the field proposes the name of a PC
    expect(screen.getByLabelText("Nom de l'appareil")).toHaveValue("PC");
  });

  it("renaming resends the subscription", async () => {
    // GIVEN a device whose notifications are on, and a babyphone that records the registrations
    const registrations: unknown[] = [];
    const push = enabledDevice();
    await renderWithPush(push, {
      routes: {
        "POST /api/notifications/subscriptions": async (request) => {
          registrations.push(await request.json());
          return Response.json({ phone_id: 7, receives_alerts: true }, { status: 201 });
        },
      },
    });

    // WHEN the parent gives the device another name
    type(screen.getByLabelText("Nom de l'appareil"), "  Chambre ");
    await press(screen.getByRole("button", { name: "Enregistrer le nom" }));

    // THEN the device keeps the name, trimmed
    expect(getDeviceName(localStorage)).toBe("Chambre");
    // AND the babyphone is sent the subscription again with the new name
    await waitFor(() => expect(registrations).toHaveLength(1));
    expect(registrations).toEqual([
      {
        name: "Chambre",
        endpoint: "https://push.example/abc",
        keys: { p256dh: "P256DH-KEY", auth: "AUTH-KEY" },
      },
    ]);
    // AND the screen says it is done, and the button is greyed (nothing left to save)
    expect(await screen.findByText("Nom enregistré.")).toBeInTheDocument();
    expect(screen.getByLabelText("Nom de l'appareil")).toHaveValue("Chambre");
    expect(screen.getByRole("button", { name: "Enregistrer le nom" })).toBeDisabled();
  });

  it("renaming without notifications only changes the name of the device", async () => {
    // GIVEN a device whose notifications are off, and a babyphone that would record any registration it got
    const registrations: unknown[] = [];
    const push = makeFakePush();
    await renderWithPush(push, {
      routes: {
        "POST /api/notifications/subscriptions": async (request) => {
          registrations.push(await request.json());
          return Response.json({ phone_id: 7, receives_alerts: true }, { status: 201 });
        },
      },
    });
    // AND the screen tells what a name is worth for now
    expect(screen.getByText(/le nom est gardé sur cet appareil/i)).toBeInTheDocument();

    // WHEN the parent gives the device another name
    type(screen.getByLabelText("Nom de l'appareil"), "Chambre");
    await press(screen.getByRole("button", { name: "Enregistrer le nom" }));

    // THEN the device keeps the name, and nothing is sent to the babyphone
    expect(getDeviceName(localStorage)).toBe("Chambre");
    expect(registrations).toEqual([]);
    // AND the screen does not say that the babyphone has it: only this device does, and the hint tells why
    expect(await screen.findByText("Nom enregistré sur cet appareil.")).toBeInTheDocument();
    expect(screen.queryByText("Nom enregistré.")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Nom de l'appareil")).toHaveAccessibleDescription(
      /le nom est gardé sur cet appareil et sera envoyé au babyphone/,
    );
  });

  it.each<[string, FakeRoute]>([
    ["does not answer", () => Promise.reject(new TypeError("Failed to fetch"))],
    ["fails", { status: 500, body: { detail: "Server error." } }],
  ])("renaming when the babyphone %s keeps the name here and says when the babyphone gets it", async (_how, route) => {
    // GIVEN a device whose notifications are on, and a babyphone that cannot register the subscription
    const push = enabledDevice();
    await renderWithPush(push, { routes: { "POST /api/notifications/subscriptions": route } });

    // WHEN the parent gives the device another name
    type(screen.getByLabelText("Nom de l'appareil"), "Chambre");
    await press(screen.getByRole("button", { name: "Enregistrer le nom" }));

    // THEN the screen says that only this device has the name for now, and that the babyphone gets it at the next opening
    expect(
      await screen.findByText("Nom enregistré sur cet appareil ; le babyphone le recevra à la prochaine ouverture."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Nom enregistré.")).not.toBeInTheDocument();
    // AND the device did keep it (the opening sends it again), and nothing is left to save
    expect(getDeviceName(localStorage)).toBe("Chambre");
    expect(screen.getByLabelText("Nom de l'appareil")).toHaveValue("Chambre");
    expect(screen.getByRole("button", { name: "Enregistrer le nom" })).toBeDisabled();
    // AND the hint of the notifications that are off is not said: they are on
    expect(screen.queryByText(/le nom est gardé sur cet appareil et sera envoyé/)).not.toBeInTheDocument();
  });

  it("typing again clears what was said of the last save", async () => {
    // GIVEN a name that was just saved
    await renderWithPush(enabledDevice());
    const field = screen.getByLabelText("Nom de l'appareil");
    type(field, "Chambre");
    await press(screen.getByRole("button", { name: "Enregistrer le nom" }));
    expect(await screen.findByText("Nom enregistré.")).toBeInTheDocument();

    // WHEN the parent types another name
    type(field, "Salon");

    // THEN the confirmation of the old one is gone
    expect(screen.queryByText("Nom enregistré.")).not.toBeInTheDocument();
  });

  it("the hint on the name goes away once the notifications are on", async () => {
    // GIVEN a device whose notifications are on
    await renderWithPush(enabledDevice());

    // THEN there is no hint about notifications under the name
    expect(screen.queryByText(/le nom est gardé sur cet appareil/i)).not.toBeInTheDocument();
  });

  it.each([
    ["empty", ""],
    ["only spaces", "    "],
  ])("a name must have a letter: %s", async (_case, text) => {
    // GIVEN the settings
    await renderSettings();
    const field = screen.getByLabelText("Nom de l'appareil");

    // WHEN the parent empties the name
    type(field, text);

    // THEN it cannot be saved
    expect(screen.getByRole("button", { name: "Enregistrer le nom" })).toBeDisabled();
  });

  it("a name has 40 characters at most, even pasted", async () => {
    // GIVEN the settings
    await renderSettings();
    const field = screen.getByLabelText<HTMLInputElement>("Nom de l'appareil");

    // WHEN the parent pastes 45 characters
    type(field, "x".repeat(45));

    // THEN only 40 are kept, and it can be saved
    expect(field.value).toBe("x".repeat(40));
    expect(field).toHaveAttribute("maxlength", "40");
    expect(screen.getByRole("button", { name: "Enregistrer le nom" })).toBeEnabled();
  });

  it("the name that was typed is not saved until the parent says so", async () => {
    // GIVEN a device with a name kept
    setDeviceName(localStorage, "Salon");
    await renderSettings();

    // WHEN the parent types another name and goes away without saving
    type(screen.getByLabelText("Nom de l'appareil"), "Chambre");

    // THEN the device still has the old one
    expect(getDeviceName(localStorage)).toBe("Salon");
  });

  it("shows the notifications of this device", async () => {
    // GIVEN a device whose notifications are on
    await renderWithPush(enabledDevice());

    // THEN the panel of the notifications says so, with the test
    expect(screen.getByText("Les notifications sont activées sur cet appareil.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Envoyer un test" })).toBeInTheDocument();
  });

  it("the notifications are switched on under the name of the device", async () => {
    // GIVEN a device with the name Salon, and a babyphone that records the registrations
    const registrations: unknown[] = [];
    const push = makeFakePush();
    setDeviceName(localStorage, "Salon");
    await renderWithPush(push, {
      routes: {
        "POST /api/notifications/subscriptions": async (request) => {
          registrations.push(await request.json());
          return Response.json({ phone_id: 7, receives_alerts: true }, { status: 201 });
        },
      },
    });

    // WHEN the parent switches the notifications on
    await press(screen.getByRole("button", { name: "Activer" }));

    // THEN the babyphone knows the device as Salon
    await waitFor(() => expect(registrations).toHaveLength(1));
    expect(registrations[0]).toMatchObject({ name: "Salon" });
  });

  it("switching the notifications on removes the reminder at once", async () => {
    // GIVEN a device whose notifications are off: the reminder of the shell shows, and the panel offers "Activer"
    const push = makeFakePush();
    await renderWithPush(push);
    expect(await screen.findByRole("link", { name: REMINDER_LINK })).toHaveAttribute("href", "/settings");

    // WHEN the parent switches them on, there, in the settings
    await press(screen.getByRole("button", { name: "Activer" }));

    // THEN the panel says they are on, and the reminder is gone without any navigation
    expect(await screen.findByText("Les notifications sont activées sur cet appareil.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: REMINDER_LINK })).not.toBeInTheDocument();
  });

  it("offers no installation when the browser does not propose it", async () => {
    // GIVEN a browser that offered nothing
    await renderSettings();

    // THEN there is no "Installer l'app"
    expect(screen.queryByRole("button", { name: "Installer l'app" })).not.toBeInTheDocument();
  });

  // The install offer is kept by `device/install.ts` for the whole page: this test comes last of its kind, and uses it up.
  it("offers Installer l'app when the browser proposes the installation, and asks inside the tap", async () => {
    // GIVEN a browser that offered the installation (the parent had chosen « Continuer sans installer »)
    const target = new EventTarget();
    captureInstallPrompt(target);
    const prompt = vi.fn<() => Promise<void>>().mockResolvedValue();
    target.dispatchEvent(
      Object.assign(new Event("beforeinstallprompt", { cancelable: true }), {
        prompt,
        userChoice: Promise.resolve({ outcome: "accepted", platform: "web" }),
      }),
    );
    await renderSettings();

    // WHEN the parent taps it
    await press(screen.getByRole("button", { name: "Installer l'app" }));

    // THEN the browser asked the parent, and the offer is used up: the button is gone
    expect(prompt).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("button", { name: "Installer l'app" })).not.toBeInTheDocument();
  });
});

describe("SettingsScreen, the version", () => {
  it("shows the version", async () => {
    // GIVEN a babyphone in version 1.4.0
    await renderSettings({ state: makeState({ version: "1.4.0" }) });

    // THEN the version is shown under its title
    const section = screen.getByRole("region", { name: "Version" });
    expect(within(section).getByText("1.4.0")).toBeInTheDocument();
  });

  it("says that the version is not known while the babyphone has not answered", async () => {
    // GIVEN no state in the cache yet
    await renderSettings({ state: null, routes: { "GET /api/state": () => new Promise<Response>(() => {}) } });

    // THEN the version is unknown, and the rest of the screen works
    expect(within(screen.getByRole("region", { name: "Version" })).getByText("inconnue")).toBeInTheDocument();
    expect(await screen.findByRole("radio", { name: "Moyenne" })).toBeInTheDocument();
  });
});
