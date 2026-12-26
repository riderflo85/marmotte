import { QueryClient } from "@tanstack/react-query";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { PreferencesOut, StateOut } from "../api/generated";
import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { isOwnModeChange, resetOwnModeActionsForTests } from "../state/ownActions.ts";
import { type FakeRoute } from "../test/fakeApi.ts";
import { stubLive } from "../test/fakeLive.ts";
import { stubMatchMedia } from "../test/fakeMatchMedia.ts";
import { renderApp } from "../test/renderApp.tsx";
import { makeState } from "../test/stateFixture.ts";
import { WIDE_QUERY } from "./useMediaQuery.ts";

/** The settings the babyphone has: a countdown of 45 s (not 30, the default: a value the field must really read). */
const PREFERENCES: PreferencesOut = {
  anti_burst_pause_s: 20,
  camera_on_demand: true,
  countdown_s: 45,
  day_night: "day",
  sensitivity: "medium",
  temperature_offset_c: 0,
};

/** What the babyphone answers when it accepts the Sieste, and the Surveillance: 200 and its new state. */
function siesteLaunched(): Response {
  return Response.json(makeState({ mode: "countdown", service: "sieste", countdown_remaining_s: 30 }));
}

function silentLaunched(): Response {
  return Response.json(makeState({ mode: "silent", service: "silent" }));
}

/** What the babyphone answers when it refuses (the body of the API: a sentence and a code). */
function refused(code: string): Response {
  return Response.json({ detail: `Refused: ${code}.`, code }, { status: 409 });
}

/**
 * Renders the app on `path`, a phone, with the state in the cache as the stream would have written it (the setup,
 * nothing launched, unless `state` says otherwise; `null` leaves the cache empty, as before the first message). The live
 * connects to nothing (`live` lists its connections), and the babyphone answers the settings (`preferences`), the state
 * (`GET /api/state`, only asked when the cache is empty) and each launch with `sieste` and `silent` (its acceptance by
 * default). `requests` lists every request that reached the babyphone, the bodies of the Sieste go into `bodies.sieste`
 * and the number of Surveillances into `bodies.silent`.
 */
async function renderSetup(
  path: string,
  options: {
    state?: StateOut | null;
    preferences?: FakeRoute;
    sieste?: (request: Request) => Response | Promise<Response>;
    silent?: (request: Request) => Response | Promise<Response>;
  } = {},
) {
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
  stubMatchMedia({ [WIDE_QUERY]: false });
  const bodies = { sieste: [] as unknown[], silent: 0 };
  const requests: string[] = [];
  const preferences = options.preferences ?? { body: PREFERENCES };
  const routes: Record<string, FakeRoute> = {
    "GET /api/state": () => {
      requests.push("GET /api/state");
      return Response.json(makeState());
    },
    "GET /api/preferences": (request) => {
      requests.push("GET /api/preferences");
      if (typeof preferences === "function") {
        return preferences(request);
      }
      return preferences.body === undefined
        ? new Response(null, { status: preferences.status ?? 200 })
        : Response.json(preferences.body, { status: preferences.status ?? 200 });
    },
    "POST /api/modes/sieste": async (request) => {
      requests.push("POST /api/modes/sieste");
      bodies.sieste.push(await request.json());
      return (options.sieste ?? siesteLaunched)(request);
    },
    "POST /api/modes/silent": (request) => {
      requests.push("POST /api/modes/silent");
      bodies.silent += 1;
      return (options.silent ?? silentLaunched)(request);
    },
  };
  // The fake live comes first: it sets the address of the client, which is part of the key of the state in the cache.
  const live = stubLive(routes);
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const state = options.state === undefined ? makeState() : options.state;
  if (state !== null) {
    queryClient.setQueryData(getStateQueryKey(), state);
  }
  const { router } = await renderApp(path, { queryClient });
  return { router, queryClient, state, live, bodies, requests };
}

/** The parent presses a button (the router needs a turn to move, as the requests do). */
async function press(name: string): Promise<void> {
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name }));
  });
}

/** The field of the duration of the countdown, once the settings have given it its value. */
async function countdownField(): Promise<HTMLInputElement> {
  const field = await screen.findByLabelText<HTMLInputElement>(/durée du compte à rebours/i);
  await waitFor(() => expect(field).toHaveValue(45));
  return field;
}

beforeEach(() => {
  resetOwnModeActionsForTests();
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("SetupFlow", () => {
  it("greys the Sieste on the setup Wi-Fi, the surveillance staying possible", async () => {
    // GIVEN / WHEN
    await renderSetup("/setup?step=mode", { state: makeState({ sieste_blocked_by: ["setup_network"] }) });

    // THEN
    const button = screen.getByRole("button", { name: "Lancer la Sieste" });
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription(
      "Le babyphone est sur son propre Wi-Fi : aucune alerte ne peut partir. Choisis un réseau.",
    );
    expect(screen.getByRole("button", { name: "Lancer la Surveillance" })).toBeEnabled();
  });

  it("framing, mic, then mode", async () => {
    // GIVEN the setup, which opens on the framing
    const { router, live } = await renderSetup("/setup");

    // THEN the live is shown, with its switch of the day and the night (once), and the two ways on
    expect(screen.getByRole("heading", { level: 2, name: "Cadrage" })).toBeInTheDocument();
    expect(document.querySelector("video")).not.toBeNull();
    expect(live.connections).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Nuit" })).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Passer" })).toBeInTheDocument();
    expect(screen.getByText("Étape 1 sur 3")).toBeInTheDocument();

    // WHEN the parent goes on
    await press("Suivant");

    // THEN it is the microphone test, and the live of the framing is closed
    expect(await screen.findByRole("heading", { level: 2, name: "Test du micro" })).toBeInTheDocument();
    expect(router.state.location.search).toEqual({ step: "mic" });
    expect(document.querySelector("video")).toBeNull();
    expect(live.connections[0]!.closed).toBe(true);
    expect(screen.getByRole("button", { name: "Lancer le test" })).toBeInTheDocument();
    expect(screen.getByText("Étape 2 sur 3")).toBeInTheDocument();

    // WHEN the parent goes on again
    await press("Suivant");

    // THEN it is the choice of the mode, with a button for each
    expect(await screen.findByRole("heading", { level: 2, name: "Choix du mode" })).toBeInTheDocument();
    expect(router.state.location.search).toEqual({ step: "mode" });
    expect(screen.getByRole("button", { name: "Lancer la Sieste" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Lancer la Surveillance" })).toBeInTheDocument();
    expect(screen.getByText("Étape 3 sur 3")).toBeInTheDocument();
    // AND the live was opened once: the other steps open none
    expect(live.connections).toHaveLength(1);
  });

  it("goes back one step at a time", async () => {
    // GIVEN the parent went from the framing to the microphone test, then to the choice of the mode
    const { router } = await renderSetup("/setup");
    await press("Suivant");
    await screen.findByRole("heading", { name: "Test du micro" });
    await press("Suivant");
    await screen.findByRole("heading", { name: "Choix du mode" });

    // WHEN the parent goes back (the back button of the phone)
    await act(async () => {
      router.history.back();
    });

    // THEN it is the microphone test again
    expect(await screen.findByRole("heading", { level: 2, name: "Test du micro" })).toBeInTheDocument();
  });

  it("skip goes to the mode", async () => {
    // GIVEN the framing
    const { live } = await renderSetup("/setup");

    // WHEN the parent skips the setup
    await press("Passer");

    // THEN it is the choice of the mode, and the live of the framing is closed
    expect(await screen.findByRole("heading", { level: 2, name: "Choix du mode" })).toBeInTheDocument();
    expect(live.connections[0]!.closed).toBe(true);
  });

  it("closes the live of the framing when the parent leaves the setup", async () => {
    // GIVEN the framing, with its live open
    const { router, live } = await renderSetup("/setup");
    expect(live.connections).toHaveLength(1);
    expect(live.connections[0]!.closed).toBe(false);

    // WHEN the parent goes to another screen
    await act(async () => {
      await router.navigate({ to: "/phones" });
    });

    // THEN the live is closed
    expect(live.connections[0]!.closed).toBe(true);
  });

  it("opens the microphone step and the mode step with no live", async () => {
    // GIVEN / WHEN the setup opens on the microphone test
    const { live } = await renderSetup("/setup?step=mic");

    // THEN the live is not opened
    expect(await screen.findByRole("heading", { level: 2, name: "Test du micro" })).toBeInTheDocument();
    expect(live.connections).toHaveLength(0);
  });

  it("countdown is prefilled and bounded", async () => {
    // GIVEN the choice of the mode, on a babyphone whose setting is 45 s
    await renderSetup("/setup?step=mode");

    // THEN the field has the setting, and both buttons can be pressed
    const field = await countdownField();
    expect(screen.getByRole("button", { name: "Lancer la Sieste" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Lancer la Surveillance" })).toBeEnabled();
    expect(screen.queryByText(/de 5 à 300 s/)).not.toBeInTheDocument();

    // WHEN the parent types a duration that is not a whole number of seconds from 5 to 300
    for (const value of ["4", "301", "", "12.5", "-5", "0"]) {
      fireEvent.change(field, { target: { value } });

      // THEN the Sieste cannot be launched, and a hint says which durations are allowed (the Surveillance has no
      // countdown: it stays possible)
      expect(screen.getByRole("button", { name: "Lancer la Sieste" })).toBeDisabled();
      expect(screen.getByText("La durée doit être un nombre entier de secondes, de 5 à 300 s.")).toBeInTheDocument();
      expect(field).toHaveAttribute("aria-invalid", "true");
      expect(screen.getByRole("button", { name: "Lancer la Surveillance" })).toBeEnabled();
    }

    // WHEN the parent types the two ends
    for (const value of ["5", "300"]) {
      fireEvent.change(field, { target: { value } });

      // THEN the Sieste can be launched again
      expect(screen.getByRole("button", { name: "Lancer la Sieste" })).toBeEnabled();
      expect(screen.queryByText(/de 5 à 300 s/)).not.toBeInTheDocument();
      expect(field).not.toHaveAttribute("aria-invalid", "true");
    }
  });

  it("does not launch the Sieste while the duration is out of bounds", async () => {
    // GIVEN a duration that is too long (the settings were read: that is the only request so far)
    const { bodies, requests } = await renderSetup("/setup?step=mode");
    fireEvent.change(await countdownField(), { target: { value: "301" } });
    expect(requests).toEqual(["GET /api/preferences"]);

    // WHEN the parent presses the button, and the requests that would have gone out have had their turn
    expect(screen.getByRole("button", { name: "Lancer la Sieste" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Lancer la Sieste" }));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    // THEN no request is sent: neither a launch nor anything else
    expect(requests).toEqual(["GET /api/preferences"]);
    expect(bodies.sieste).toEqual([]);
    expect(isOwnModeChange(Date.now())).toBe(false);
  });

  it("launching the sieste without touching the field sends the setting", async () => {
    // GIVEN the choice of the mode, on a babyphone whose setting is 45 s
    const { router, bodies } = await renderSetup("/setup?step=mode");
    await countdownField();

    // WHEN the parent launches the Sieste as it is
    await press("Lancer la Sieste");

    // THEN the babyphone received the setting, and the app is on the live
    await waitFor(() => expect(router.state.location.pathname).toBe("/live"));
    expect(bodies.sieste).toEqual([{ countdown_s: 45 }]);
  });

  it("says the set duration could not be read, and lets the parent choose it", async () => {
    // GIVEN a babyphone that does not give its settings (the Surveillance does not need them)
    await renderSetup("/setup?step=mode", { preferences: { status: 500, body: { detail: "Server error." } } });
    const field = await screen.findByLabelText<HTMLInputElement>(/durée du compte à rebours/i);

    // THEN the field is empty and the hint says why, instead of blaming the parent
    expect(await screen.findByText("La durée réglée n'a pas pu être lue : choisis-la ici.")).toBeInTheDocument();
    expect(field).toHaveValue(null);
    expect(field).not.toHaveAttribute("aria-invalid", "true");
    expect(screen.queryByText(/de 5 à 300 s/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Lancer la Sieste" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Lancer la Surveillance" })).toBeEnabled();

    // WHEN the parent chooses a duration
    fireEvent.change(field, { target: { value: "20" } });

    // THEN the Sieste can be launched, and the hint is gone
    expect(screen.getByRole("button", { name: "Lancer la Sieste" })).toBeEnabled();
    expect(screen.queryByText(/n'a pas pu être lue/)).not.toBeInTheDocument();

    // WHEN what the parent types is a mistake
    fireEvent.change(field, { target: { value: "2" } });

    // THEN it is the usual hint that says so
    expect(screen.getByText("La durée doit être un nombre entier de secondes, de 5 à 300 s.")).toBeInTheDocument();
    expect(field).toHaveAttribute("aria-invalid", "true");
  });

  it("launching the sieste sends the countdown and opens the live", async () => {
    // GIVEN the choice of the mode, and a countdown of 90 s typed by the parent (the setting is 45 s)
    const { router, bodies, queryClient, state } = await renderSetup("/setup?step=mode");
    fireEvent.change(await countdownField(), { target: { value: "90" } });

    // WHEN the parent launches the Sieste
    await press("Lancer la Sieste");

    // THEN the babyphone received the countdown, and the app is on the live
    await waitFor(() => expect(router.state.location.pathname).toBe("/live"));
    expect(bodies.sieste).toEqual([{ countdown_s: 90 }]);
    expect(await screen.findByRole("heading", { level: 1, name: "Live" })).toBeInTheDocument();
    // AND the change of mode that follows is this device's own (the screens do not announce it as coming from elsewhere)
    expect(isOwnModeChange(Date.now())).toBe(true);
    // AND the state in the cache is still the one of the stream: the new mode comes with it
    expect(queryClient.getQueryData(getStateQueryKey())).toBe(state);
  });

  it("launching the surveillance opens the live", async () => {
    // GIVEN the choice of the mode
    const { router, bodies } = await renderSetup("/setup?step=mode");
    await countdownField();

    // WHEN the parent launches the Surveillance
    await press("Lancer la Surveillance");

    // THEN the babyphone was asked once, the change is this device's own, and the app is on the live
    await waitFor(() => expect(router.state.location.pathname).toBe("/live"));
    expect(bodies.silent).toBe(1);
    expect(bodies.sieste).toEqual([]);
    expect(isOwnModeChange(Date.now())).toBe(true);
  });

  it.each([
    ["Sieste", "Lancer la Sieste"],
    ["Surveillance", "Lancer la Surveillance"],
  ])("notes the launch of the %s when the request starts, before the answer", async (_mode, button) => {
    // GIVEN a babyphone that takes its time to answer (the stream may bring its new state before the answer)
    let answer!: (response: Response) => void;
    const pending = new Promise<Response>((resolve) => {
      answer = resolve;
    });
    const { router, requests } = await renderSetup("/setup?step=mode", {
      sieste: () => pending,
      silent: () => pending,
    });
    await countdownField();
    expect(isOwnModeChange(Date.now())).toBe(false);

    // WHEN the parent launches the mode, and the request is on its way
    await press(button);
    await waitFor(() => expect(requests.filter((request) => request.startsWith("POST"))).toHaveLength(1));

    // THEN a change of mode received now is this device's own, though the answer has not come
    expect(isOwnModeChange(Date.now())).toBe(true);
    expect(router.state.location.pathname).toBe("/setup");

    // WHEN the babyphone answers
    await act(async () => {
      answer(Response.json(makeState({ mode: "silent", service: "silent" })));
    });
    await waitFor(() => expect(router.state.location.pathname).toBe("/live"));
  });

  it("both buttons wait for the answer of a launch", async () => {
    // GIVEN a babyphone that takes its time to answer the Sieste
    let answer!: (response: Response) => void;
    const pending = new Promise<Response>((resolve) => {
      answer = resolve;
    });
    const { router, bodies } = await renderSetup("/setup?step=mode", { sieste: () => pending });
    await countdownField();

    // WHEN the parent launches the Sieste
    await press("Lancer la Sieste");

    // THEN neither button can be pressed again while the answer is awaited
    await waitFor(() => expect(bodies.sieste).toHaveLength(1));
    expect(screen.getByRole("button", { name: "Lancer la Sieste" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Lancer la Surveillance" })).toBeDisabled();

    // WHEN the babyphone answers
    await act(async () => {
      answer(siesteLaunched());
    });

    // THEN the app is on the live
    await waitFor(() => expect(router.state.location.pathname).toBe("/live"));
  });

  it("a refused mode is greyed with its reason and link", async () => {
    // GIVEN a babyphone that refuses both modes: nobody receives the alerts (the micro is not ok either)
    await renderSetup("/setup?step=mode", {
      state: makeState({ sieste_blocked_by: ["no_recipient", "mic_not_ok"], silent_blocked_by: ["no_recipient"] }),
    });
    await countdownField();

    // THEN each button is greyed, with the text of the first reason only, and a link to the phones
    for (const [group, button] of [
      ["Sieste", "Lancer la Sieste"],
      ["Surveillance", "Lancer la Surveillance"],
    ]) {
      const section = within(screen.getByRole("group", { name: group }));
      const launch = section.getByRole("button", { name: button });
      expect(launch).toBeDisabled();
      expect(launch).toHaveAccessibleDescription(/Aucun appareil ne reçoit les alertes/);
      expect(section.getByText(/Aucun appareil ne reçoit les alertes/)).toBeInTheDocument();
      expect(section.getByRole("link", { name: "Choisir les appareils" })).toHaveAttribute("href", "/phones");
    }
    expect(screen.queryByText(/Le micro ne marche pas/)).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Refaire le test du micro" })).not.toBeInTheDocument();
  });

  it("a mode refused because no device can receive the alerts links to the phones", async () => {
    // GIVEN a babyphone whose devices all have an invalid subscription: both modes are refused
    await renderSetup("/setup?step=mode", {
      state: makeState({ sieste_blocked_by: ["no_valid_recipient"], silent_blocked_by: ["no_valid_recipient"] }),
    });
    await countdownField();

    // THEN each button is greyed with the reason and a link to the phones (where the invalid subscriptions are shown)
    for (const [group, button] of [
      ["Sieste", "Lancer la Sieste"],
      ["Surveillance", "Lancer la Surveillance"],
    ]) {
      const section = within(screen.getByRole("group", { name: group }));
      expect(section.getByRole("button", { name: button })).toBeDisabled();
      expect(section.getByText(/Aucun appareil ne peut recevoir les alertes/)).toBeInTheDocument();
      expect(section.getByRole("link", { name: "Voir les appareils" })).toHaveAttribute("href", "/phones");
    }
  });

  it("a Sieste refused for the micro links to the test, and the Surveillance stays possible", async () => {
    // GIVEN a micro that does not work: the Sieste is refused, not the Surveillance
    await renderSetup("/setup?step=mode", { state: makeState({ sieste_blocked_by: ["mic_not_ok"] }) });
    await countdownField();

    // THEN the Sieste is greyed with the reason and a link to the test, and the Surveillance can be launched
    const sieste = within(screen.getByRole("group", { name: "Sieste" }));
    expect(sieste.getByRole("button", { name: "Lancer la Sieste" })).toBeDisabled();
    expect(sieste.getByText(/Le micro ne marche pas/)).toBeInTheDocument();
    const link = sieste.getByRole("link", { name: "Refaire le test du micro" });
    expect(link).toHaveAttribute("href", "/setup?step=mic");
    expect(screen.getByRole("button", { name: "Lancer la Surveillance" })).toBeEnabled();
    expect(within(screen.getByRole("group", { name: "Surveillance" })).queryByRole("link")).not.toBeInTheDocument();

    // WHEN the parent follows the link
    await act(async () => {
      fireEvent.click(link);
    });

    // THEN it is the microphone test
    expect(await screen.findByRole("heading", { level: 2, name: "Test du micro" })).toBeInTheDocument();
  });

  it("a refused mode with no link gives its reason alone", async () => {
    // GIVEN a Sieste that is already running (the Surveillance is possible)
    await renderSetup("/setup?step=mode", { state: makeState({ sieste_blocked_by: ["already_running"] }) });
    await countdownField();

    // THEN the Sieste is greyed with the reason, and no link goes with it
    const sieste = within(screen.getByRole("group", { name: "Sieste" }));
    expect(sieste.getByRole("button", { name: "Lancer la Sieste" })).toBeDisabled();
    expect(sieste.getByText("C'est déjà lancé.")).toBeInTheDocument();
    expect(sieste.queryByRole("link")).not.toBeInTheDocument();
  });

  it("shows the refusal of a launch, and stays on the setup", async () => {
    // GIVEN a babyphone that refuses the Sieste when it is asked (the state of the cache was late)
    const { router } = await renderSetup("/setup?step=mode", { sieste: () => refused("mic_not_ok") });
    await countdownField();

    // WHEN the parent launches the Sieste
    await press("Lancer la Sieste");

    // THEN the text of the refusal is shown, and the app stays where it is
    expect(await screen.findByRole("alert")).toHaveTextContent("Le micro ne marche pas : la Sieste est impossible.");
    expect(router.state.location.pathname).toBe("/setup");
    // AND the parent can try again
    expect(screen.getByRole("button", { name: "Lancer la Sieste" })).toBeEnabled();
  });

  it("says so when the babyphone cannot be reached for a launch", async () => {
    // GIVEN a babyphone that does not answer
    const { router } = await renderSetup("/setup?step=mode", {
      silent: () => {
        throw new TypeError("Failed to fetch");
      },
    });
    await countdownField();

    // WHEN the parent launches the Surveillance
    await press("Lancer la Surveillance");

    // THEN a message says so, and the app stays where it is
    expect(await screen.findByRole("alert")).toHaveTextContent("Le babyphone ne répond pas.");
    expect(router.state.location.pathname).toBe("/setup");
    // AND the launch stays noted: the request may have gone through, and its change of mode would be this device's own
    expect(isOwnModeChange(Date.now())).toBe(true);
  });

  it("setup in service goes back to the state", async () => {
    // GIVEN a babyphone that is in service (the Sieste)
    const { router, live } = await renderSetup("/setup", { state: makeState({ mode: "sieste", service: "sieste" }) });

    // THEN the app is on the state, not on the setup, and no live was opened for the framing
    expect(await screen.findByRole("heading", { level: 1, name: "État" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
    expect(screen.queryByRole("heading", { name: "Mise en place" })).not.toBeInTheDocument();
    expect(live.connections).toHaveLength(0);
  });

  it("setup with no state yet is shown, not redirected", async () => {
    // GIVEN an app that has not heard of the babyphone yet (the cache of the state is empty)
    const { router, requests } = await renderSetup("/setup", { state: null });

    // THEN the setup is shown: there is nothing to tell it is in service (the state is then read as usual)
    expect(await screen.findByRole("heading", { level: 1, name: "Mise en place" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/setup");
    await waitFor(() => expect(requests).toContain("GET /api/state"));
  });

  it("setup stays open when the babyphone goes into service meanwhile", async () => {
    // GIVEN the choice of the mode, open on a babyphone that is not in service
    const { router, queryClient } = await renderSetup("/setup?step=mode");
    await countdownField();

    // WHEN another device launches the Sieste (the stream brings a state in service)
    act(() => {
      queryClient.setQueryData(
        getStateQueryKey(),
        makeState({ mode: "countdown", service: "sieste", sieste_blocked_by: ["already_running"] }),
      );
    });

    // THEN the screen does not move by itself (it changes at opening and after this device's own action): the Sieste is
    // greyed with its reason
    expect(router.state.location.pathname).toBe("/setup");
    expect(screen.getByRole("heading", { level: 1, name: "Mise en place" })).toBeInTheDocument();
    expect(await screen.findByText("C'est déjà lancé.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Lancer la Sieste" })).toBeDisabled();
  });

  it("setup in service goes back to the state, countdown included", async () => {
    // GIVEN a babyphone that counts down to its Sieste (in service, whatever its mode)
    const { router } = await renderSetup("/setup?step=mode", {
      state: makeState({ mode: "countdown", service: "sieste", countdown_remaining_s: 20 }),
    });

    // THEN the app is on the state
    expect(await screen.findByRole("heading", { level: 1, name: "État" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
  });
});
