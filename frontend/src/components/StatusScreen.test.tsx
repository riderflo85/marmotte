import { act, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { StateOut } from "../api/generated";
import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { isOwnModeChange, resetOwnModeActionsForTests } from "../state/ownActions.ts";
import { renderAppWithState } from "../test/renderAppWithState.tsx";
import { ringAlarm } from "../test/ringAlarm.ts";
import { makePhone, makeState } from "../test/stateFixture.ts";
import { streamBrings, streamIs } from "../test/stream.ts";

/** A parent's phone that receives the alerts: the babyphone can launch. */
const RECIPIENT = makePhone();

/** A state of the babyphone in service for a recipient: `overrides` change what the test needs. */
function inService(overrides: Parameters<typeof makeState>[0] = {}): StateOut {
  return makeState({ mode: "sieste", service: "sieste", recipients: [RECIPIENT], ...overrides });
}

/** A state of the babyphone in the setup with a recipient: nothing launched. */
function outOfService(overrides: Parameters<typeof makeState>[0] = {}): StateOut {
  return makeState({ recipients: [RECIPIENT], ...overrides });
}

/** The parent presses a button (the router and the requests need a turn to move). */
async function press(name: string): Promise<void> {
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name }));
  });
}

beforeEach(() => {
  resetOwnModeActionsForTests();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("StatusScreen", () => {
  it.each([
    ["starting", makeState({ mode: "starting", startup_remaining_s: 90 }), "Démarrage… encore 1 min 30"],
    ["setup", makeState({ mode: "setup" }), "Mise en place"],
    ["countdown", makeState({ mode: "countdown", service: "sieste", countdown_remaining_s: 25 }), "Sieste dans 25 s"],
    ["sieste", makeState({ mode: "sieste", service: "sieste" }), "Sieste"],
    ["silent", makeState({ mode: "silent", service: "silent" }), "Surveillance silencieuse"],
    ["maintenance", makeState({ mode: "maintenance" }), "Maintenance"],
  ])("shows each mode with its countdown: %s", async (_mode, state, title) => {
    // GIVEN the babyphone in a mode
    // WHEN the state screen opens
    await renderAppWithState(state);

    // THEN the mode is the big title, with its countdown when it has one
    expect(await screen.findByRole("heading", { level: 2, name: title })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "État" })).toBeInTheDocument();
  });

  it("counts the countdown down by itself between two messages", async () => {
    // GIVEN a countdown of 25 s that the stream announced just now
    vi.useFakeTimers();
    await renderAppWithState(makeState({ mode: "countdown", service: "sieste", countdown_remaining_s: 25 }));
    expect(screen.getByRole("heading", { level: 2, name: "Sieste dans 25 s" })).toBeInTheDocument();

    // WHEN 10 s pass with no new message
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });

    // THEN the screen counts down by itself
    expect(screen.getByRole("heading", { level: 2, name: "Sieste dans 15 s" })).toBeInTheDocument();
  });

  it.each([
    ["wifi", "2.4", 1],
    ["wifi", "5", 0],
    ["ethernet", "2.4", 0],
  ] as const)("warns about the image on a Wi-Fi in 2.4 GHz only: %s %s", async (link, band, count) => {
    // GIVEN / WHEN
    await renderAppWithState(makeState({ network: { link, ssid: "Maison", band } }));

    // THEN
    expect(screen.queryAllByText("Wi-Fi en 2,4 GHz : l'image peut se figer.")).toHaveLength(count);
  });

  it("greys the Sieste on the setup Wi-Fi, with its reason", async () => {
    // GIVEN a surveillance on the setup Wi-Fi
    await renderAppWithState(inService({ mode: "silent", service: "silent", sieste_blocked_by: ["setup_network"] }));

    // THEN
    const button = screen.getByRole("button", { name: "Lancer la Sieste" });
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription(
      "Le babyphone est sur son propre Wi-Fi : aucune alerte ne peut partir. Choisis un réseau.",
    );
  });

  it("shows the microphone, the camera and the network", async () => {
    // GIVEN a babyphone whose micro and network are fine and whose camera sleeps (on demand)
    await renderAppWithState(
      makeState({ camera: { status: "standby" }, mic: { status: "ok" }, network: { status: "ok" } }),
    );

    // THEN each part has its indicator
    const indicators = await screen.findByRole("list", { name: "Indicateurs du babyphone" });
    expect(within(indicators).getByText("Micro : ok")).toBeInTheDocument();
    expect(within(indicators).getByText("Caméra : en veille")).toBeInTheDocument();
    expect(within(indicators).getByText("Réseau : ok")).toBeInTheDocument();
  });

  it.each([
    [{ mic: { status: "unknown" } }, "Micro : inconnu"],
    [{ camera: { status: "unknown" } }, "Caméra : inconnue"],
    [{ network: { status: "unknown" } }, "Réseau : inconnu"],
    [{ network: { status: "failed" } }, "Réseau : en panne"],
    [{ camera: { status: "failed" } }, "Caméra : en panne"],
  ] as const)("an indicator can be unknown or failed: %j", async (overrides, text) => {
    // GIVEN a part of the babyphone that is unknown or failed
    await renderAppWithState(makeState(overrides));

    // THEN its indicator says so
    expect(await screen.findByText(text)).toBeInTheDocument();
  });

  it.each([
    [{ status: "ok", internet_lost: true }, "⚠ Réseau : sans internet", "bad"],
    [{ status: "ok", internet_lost: false }, "✓ Réseau : ok", "good"],
    [{ status: "failed", internet_lost: true }, "⚠ Réseau : en panne", "bad"],
    [{ status: "unknown", internet_lost: true }, "? Réseau : inconnu", "unknown"],
  ] as const)("the network indicator says a lost internet: %j", async (network, text, level) => {
    // GIVEN a network with or without internet
    await renderAppWithState(makeState({ network }));

    // THEN its indicator says so, and only a working network is called without internet
    const indicators = await screen.findByRole("list", { name: "Indicateurs du babyphone" });
    const item = within(indicators).getAllByRole("listitem")[3];
    expect(item).toHaveTextContent(text);
    expect(item).toHaveAttribute("data-level", level);
  });

  it.each(["silent", "test_failed"] as const)("mic failed (%s) offers the test again", async (status) => {
    // GIVEN a micro that is out of order
    const { requests } = await renderAppWithState(makeState({ mic: { status } }), {
      routes: { "POST /api/mic-test": { status: 202, body: { state: "running", remaining_s: 5 } } },
    });

    // THEN the screen says that the alerts cannot go, and offers the test
    expect(await screen.findByText("Les alertes ne peuvent pas partir")).toBeInTheDocument();
    expect(screen.getByText("Micro : en panne")).toBeInTheDocument();

    // WHEN the parent asks to do the test again
    await press("Refaire le test");

    // THEN the test of the micro opens in place, as in the setup (same component)
    expect(screen.getByText("Fais du bruit pendant 5 s (parle, tape dans tes mains)")).toBeInTheDocument();
    expect(requests).toEqual([]);

    // WHEN the parent starts it
    await press("Lancer le test");

    // THEN the babyphone is asked to run it
    expect(requests).toEqual(["POST /api/mic-test"]);
  });

  it("mic ok offers no test, and an unknown micro is not a failure", async () => {
    // GIVEN a micro that works, then one that is not known yet
    const { queryClient } = await renderAppWithState(makeState({ mic: { status: "ok" } }));
    expect(screen.queryByText("Les alertes ne peuvent pas partir")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Refaire le test" })).not.toBeInTheDocument();

    // WHEN the micro becomes unknown (the detection restarts)
    await streamBrings(queryClient, makeState({ mic: { status: "unknown" } }));

    // THEN there is still no failure
    expect(screen.queryByText("Les alertes ne peuvent pas partir")).not.toBeInTheDocument();
    expect(screen.getByText("Micro : inconnu")).toBeInTheDocument();
  });

  it("camera failed can be accepted and becomes an indicator", async () => {
    // GIVEN a camera that is out of order and that the parents did not accept yet
    const failed = inService({ camera: { status: "failed", failure_accepted: false } });
    const { requests, queryClient } = await renderAppWithState(failed, {
      routes: {
        "POST /api/camera/accept-failure": {
          body: makeState({ camera: { status: "failed", failure_accepted: true } }),
        },
      },
    });

    // THEN the screen warns about it, and offers "J'ai compris"
    expect(await screen.findByText("Caméra en panne")).toBeInTheDocument();
    expect(screen.getByText("Les alertes continuent.")).toBeInTheDocument();

    // WHEN the parent accepts
    await press("J'ai compris");

    // THEN the babyphone was told, and nothing was written into the cache of the state (the stream brings the news)
    expect(requests).toEqual(["POST /api/camera/accept-failure"]);
    expect(queryClient.getQueryData(getStateQueryKey())).toBe(failed);

    // WHEN the stream brings the state with the failure accepted
    await streamBrings(queryClient, makeState({ camera: { status: "failed", failure_accepted: true } }));

    // THEN the warning and its button are gone, and a small indicator stays
    expect(screen.queryByText("Les alertes continuent.")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "J'ai compris" })).not.toBeInTheDocument();
    expect(screen.getByText("Caméra : en panne")).toBeInTheDocument();
  });

  it("a refused acceptance of the camera says why", async () => {
    // GIVEN a camera in failure that the babyphone sees as back by the time the parent accepts
    await renderAppWithState(makeState({ camera: { status: "failed" } }), {
      routes: {
        "POST /api/camera/accept-failure": {
          status: 409,
          body: { detail: "The camera is not failed.", code: "camera_not_failed" },
        },
      },
    });

    // WHEN the parent accepts
    await press("J'ai compris");

    // THEN the screen says why it did not go through
    expect(await screen.findByRole("alert")).toHaveTextContent("La caméra n'est pas en panne.");
  });

  it("standby is not a failure", async () => {
    // GIVEN a camera on demand that sleeps
    await renderAppWithState(makeState({ camera: { status: "standby" } }));

    // THEN it is an indicator "en veille", with no warning and nothing to accept
    expect(await screen.findByText("Caméra : en veille")).toBeInTheDocument();
    expect(screen.queryByText("Caméra en panne")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "J'ai compris" })).not.toBeInTheDocument();
  });

  it.each([
    ["nobody is listed", makeState({ recipients: [] })],
    ["nobody receives the alerts", makeState({ recipients: [makePhone({ receives_alerts: false })] })],
    ["nobody has a valid subscription", makeState({ recipients: [makePhone({ subscription_valid: false })] })],
  ])("no valid recipient shows the big alert: %s", async (_case, state) => {
    // GIVEN a babyphone that no phone could be warned by
    await renderAppWithState(state);

    // THEN the big alert says so, with a link to the phones
    expect(await screen.findByText("Aucun appareil ne recevra les alertes")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Voir les appareils" })).toHaveAttribute("href", "/phones");
  });

  it("a valid recipient shows no big alert", async () => {
    // GIVEN a phone that receives the alerts and can get them
    await renderAppWithState(outOfService());

    // THEN there is no alert
    expect(await screen.findByRole("heading", { level: 2, name: "Mise en place" })).toBeInTheDocument();
    expect(screen.queryByText("Aucun appareil ne recevra les alertes")).not.toBeInTheDocument();
  });

  it("a late renewal of the certificate shows an alert, which goes away with the next state", async () => {
    // GIVEN a babyphone whose certificate has 13 days left and should have been renewed
    const { queryClient } = await renderAppWithState(
      outOfService({ certificate: { expires_in_days: 13, renewal_late: true } }),
    );

    // THEN the alert says how many days are left
    const alert = await screen.findByRole("region", { name: "Certificat" });
    expect(alert).toHaveTextContent(
      "Le certificat du babyphone expire dans 13 jours. Laisse-le branché sur un réseau qui a internet.",
    );

    // WHEN the stream brings a state with a renewed certificate
    await streamBrings(queryClient, outOfService({ certificate: { expires_in_days: 60, renewal_late: false } }));

    // THEN the alert is gone, without reloading the app
    expect(screen.queryByRole("region", { name: "Certificat" })).not.toBeInTheDocument();
  });

  it("a certificate that is not late shows no alert", async () => {
    // GIVEN a babyphone whose certificate has 40 days left
    await renderAppWithState(outOfService({ certificate: { expires_in_days: 40, renewal_late: false } }));

    // THEN there is no alert
    expect(await screen.findByRole("heading", { level: 2, name: "Mise en place" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Certificat" })).not.toBeInTheDocument();
  });

  it("a certificate that is not known shows no alert", async () => {
    // GIVEN a babyphone that does not know its certificate (null days, not late)
    await renderAppWithState(outOfService({ certificate: { expires_in_days: null, renewal_late: false } }));

    // THEN there is no alert
    expect(await screen.findByRole("heading", { level: 2, name: "Mise en place" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Certificat" })).not.toBeInTheDocument();
  });

  it("out of service offers the live and the setup", async () => {
    // GIVEN a babyphone with nothing launched
    await renderAppWithState(outOfService());

    // THEN the parent can see the live and go to the setup, and has nothing to end
    expect(await screen.findByRole("link", { name: "Voir le live" })).toHaveAttribute("href", "/live");
    expect(screen.getByRole("link", { name: "Mise en place" })).toHaveAttribute("href", "/setup?step=framing");
    expect(screen.queryByRole("button", { name: /^Terminer/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Lancer/ })).not.toBeInTheDocument();
  });

  it("a sieste offers the surveillance and its end, and no setup", async () => {
    // GIVEN a babyphone in the sieste
    await renderAppWithState(inService());

    // THEN the parent can see the live, switch to the surveillance, or end the sieste
    expect(await screen.findByRole("link", { name: "Voir le live" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Lancer la Surveillance" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Terminer la sieste" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Lancer la Sieste" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Mise en place" })).not.toBeInTheDocument();
  });

  it("a surveillance offers the sieste and its end", async () => {
    // GIVEN a babyphone in the silent surveillance
    await renderAppWithState(inService({ mode: "silent", service: "silent" }));

    // THEN the parent can start the sieste, or end the surveillance
    expect(await screen.findByRole("button", { name: "Lancer la Sieste" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Terminer la surveillance" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Lancer la Surveillance" })).not.toBeInTheDocument();
  });

  it("a babyphone that restarts in a sieste can be ended", async () => {
    // GIVEN a babyphone that restarts in the middle of a sieste (mode `starting`, service `sieste`)
    await renderAppWithState(inService({ mode: "starting", startup_remaining_s: 100 }));

    // THEN "Terminer la sieste" is there, and no setup is offered
    expect(await screen.findByRole("button", { name: "Terminer la sieste" })).toBeEnabled();
    expect(screen.queryByRole("link", { name: "Mise en place" })).not.toBeInTheDocument();
  });

  it("terminate asks first and stays on the state", async () => {
    // GIVEN a babyphone in the sieste, the parent on the state
    const { router, requests, queryClient } = await renderAppWithState(inService(), {
      routes: { "POST /api/modes/end": { body: outOfService() } },
    });
    const before = queryClient.getQueryData(getStateQueryKey());

    // WHEN the parent presses "Terminer la sieste"
    await press("Terminer la sieste");

    // THEN a window asks first, and says what the answer costs; nothing was sent, and the screen did not change
    const dialog = screen.getByRole("dialog", { name: "Terminer la sieste ?" });
    expect(within(dialog).getByText("Plus aucune alerte ne partira.")).toBeInTheDocument();
    expect(requests).toEqual([]);
    expect(router.state.location.pathname).toBe("/");

    // WHEN the parent gives up
    await press("Annuler");

    // THEN the window is gone and nothing was sent
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(requests).toEqual([]);

    // WHEN the parent asks again and goes through
    await press("Terminer la sieste");
    await press("Terminer");

    // THEN the sieste is ended, the app is on the state, and the cache of the state is untouched (the stream brings it)
    expect(requests).toEqual(["POST /api/modes/end"]);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
    expect(queryClient.getQueryData(getStateQueryKey())).toBe(before);
  });

  it("terminating the surveillance asks the question of the surveillance", async () => {
    // GIVEN a babyphone in the surveillance
    await renderAppWithState(inService({ mode: "silent", service: "silent" }));

    // WHEN the parent presses "Terminer la surveillance"
    await press("Terminer la surveillance");

    // THEN the window asks about the surveillance, with no word about alerts (none were going)
    const dialog = screen.getByRole("dialog", { name: "Terminer la surveillance ?" });
    expect(within(dialog).queryByText("Plus aucune alerte ne partira.")).not.toBeInTheDocument();
  });

  it("the Escape key of the window gives up", async () => {
    // GIVEN the window that asks whether to end the sieste
    const { requests } = await renderAppWithState(inService());
    await press("Terminer la sieste");
    const dialog = screen.getByRole("dialog", { name: "Terminer la sieste ?" });

    // WHEN the parent presses Escape (the browser fires `cancel`)
    await act(async () => {
      fireEvent(dialog, new Event("cancel", { cancelable: true }));
    });

    // THEN the window is gone, and nothing was sent
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(requests).toEqual([]);
  });

  it.each(["Annuler", "Escape"])("closing the window with %s gives the focus back to the button", async (how) => {
    // GIVEN a parent who focused "Terminer la sieste" and pressed it, and whose window took the focus (as the browser's
    // window does: its first button)
    await renderAppWithState(inService());
    const asker = screen.getByRole("button", { name: "Terminer la sieste" });
    asker.focus();
    await press("Terminer la sieste");
    screen.getByRole("button", { name: "Annuler" }).focus();
    expect(asker).not.toHaveFocus();

    // WHEN the parent closes the window
    if (how === "Annuler") {
      await press("Annuler");
    } else {
      await act(async () => {
        fireEvent(screen.getByRole("dialog"), new Event("cancel", { cancelable: true }));
      });
    }

    // THEN the window is gone and the focus is back on the button that asked
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(asker).toHaveFocus();
  });

  it.each([
    ["the sieste is ended elsewhere", () => outOfService()],
    ["the sieste is swapped for the surveillance elsewhere", () => inService({ mode: "silent", service: "silent" })],
  ])("the window closes when %s", async (_case, after) => {
    // GIVEN the window that asks whether to end the sieste
    const { queryClient, requests } = await renderAppWithState(inService(), {
      routes: { "POST /api/modes/end": { body: outOfService() } },
    });
    await press("Terminer la sieste");
    expect(screen.getByRole("dialog", { name: "Terminer la sieste ?" })).toBeInTheDocument();

    // WHEN the stream brings the news that the service is not the one that was asked about
    await streamBrings(queryClient, after());

    // THEN the window is gone (it must not flip to another question that the parent would confirm unaware), and nothing
    // was sent
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(requests).toEqual([]);
  });

  it("the window closes when the alarm rings, so that the alarm can be stopped", async () => {
    // GIVEN the window that asks whether to end the sieste (a modal window makes the rest of the page inert, the alarm
    // included)
    const { requests } = await renderAppWithState(inService(), {
      routes: { "POST /api/modes/end": { body: outOfService() } },
    });
    await press("Terminer la sieste");
    expect(screen.getByRole("dialog", { name: "Terminer la sieste ?" })).toBeInTheDocument();

    // WHEN the babyphone says nothing for 2 min: the alarm rings
    ringAlarm(true);

    // THEN the window is gone, nothing was sent, and the alarm can be stopped
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(requests).toEqual([]);
    expect(screen.getByRole("button", { name: "Arrêter l'alarme" })).toBeInTheDocument();
  });

  it("the window can be opened again once the alarm is stopped", async () => {
    // GIVEN an alarm that rang while the window was open, and that the parent stopped
    await renderAppWithState(inService());
    await press("Terminer la sieste");
    ringAlarm(true);
    await press("Arrêter l'alarme");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    // WHEN the parent asks again to end the sieste
    await press("Terminer la sieste");

    // THEN the window asks, as the first time
    expect(screen.getByRole("dialog", { name: "Terminer la sieste ?" })).toBeInTheDocument();
  });

  it("the window stays while the service does not change", async () => {
    // GIVEN the window that asks whether to end the sieste
    const { queryClient } = await renderAppWithState(inService({ mode: "countdown", countdown_remaining_s: 20 }));
    await press("Terminer la sieste");

    // WHEN the countdown ends (same service: the stream brings the sieste)
    await streamBrings(queryClient, inService());

    // THEN the window is still there
    expect(screen.getByRole("dialog", { name: "Terminer la sieste ?" })).toBeInTheDocument();
  });

  it("ending from the live of a wide screen goes to the state", async () => {
    // GIVEN a tablet on the live, the babyphone in the sieste
    const { router } = await renderAppWithState(inService(), {
      path: "/live",
      wide: true,
      routes: { "POST /api/modes/end": { body: outOfService() } },
    });
    expect(router.state.location.pathname).toBe("/live");

    // WHEN the parent ends the sieste
    await press("Terminer la sieste");
    await press("Terminer");

    // THEN the app is on the state
    expect(router.state.location.pathname).toBe("/");
  });

  it("a refused end says why and stays", async () => {
    // GIVEN a sieste that another parent ended a moment ago (the babyphone answers `not_in_service`)
    const { router } = await renderAppWithState(inService(), {
      routes: {
        "POST /api/modes/end": { status: 409, body: { detail: "Nothing is running.", code: "not_in_service" } },
      },
    });

    // WHEN the parent ends it
    await press("Terminer la sieste");
    await press("Terminer");

    // THEN the screen says why, and does not move
    expect(await screen.findByRole("alert")).toHaveTextContent("Rien n'est en cours.");
    expect(router.state.location.pathname).toBe("/");
  });

  it("launching the surveillance from the sieste goes to the live", async () => {
    // GIVEN a babyphone in the sieste
    const { router, requests, queryClient } = await renderAppWithState(inService(), {
      routes: { "POST /api/modes/silent": { body: inService({ mode: "silent", service: "silent" }) } },
    });
    const before = queryClient.getQueryData(getStateQueryKey());

    // WHEN the parent launches the surveillance
    await press("Lancer la Surveillance");

    // THEN the request was sent, the app is on the live, and the cache of the state is untouched (the stream brings it)
    expect(requests).toEqual(["POST /api/modes/silent"]);
    expect(router.state.location.pathname).toBe("/live");
    expect(queryClient.getQueryData(getStateQueryKey())).toBe(before);
  });

  it("launching the sieste from the surveillance uses the countdown of the babyphone", async () => {
    // GIVEN a babyphone in the surveillance
    let body: unknown;
    const { router, queryClient } = await renderAppWithState(inService({ mode: "silent", service: "silent" }), {
      routes: {
        "POST /api/modes/sieste": async (request) => {
          body = await request.json();
          return Response.json(inService({ mode: "countdown", countdown_remaining_s: 30 }));
        },
      },
    });

    const before = queryClient.getQueryData(getStateQueryKey());

    // WHEN the parent launches the sieste
    await press("Lancer la Sieste");

    // THEN no countdown was given (the babyphone takes the one that is set), the app is on the live, the change is this
    // device's own, and the cache of the state is untouched (the stream brings it)
    expect(body).toEqual({});
    expect(router.state.location.pathname).toBe("/live");
    expect(isOwnModeChange(Date.now())).toBe(true);
    expect(queryClient.getQueryData(getStateQueryKey())).toBe(before);
  });

  it("every mode action notes itself as this device's own when the request is sent", async () => {
    // GIVEN a babyphone in the sieste, whose answer to the next request never comes
    await renderAppWithState(inService(), {
      routes: { "POST /api/modes/silent": () => new Promise<Response>(() => {}) },
    });
    expect(isOwnModeChange(Date.now())).toBe(false);

    // WHEN the parent launches the surveillance
    await press("Lancer la Surveillance");

    // THEN the change that follows is its own, though the request has not been answered yet
    expect(isOwnModeChange(Date.now())).toBe(true);
  });

  it("ending notes itself as this device's own too", async () => {
    // GIVEN a babyphone in the sieste, whose answer to the end never comes
    await renderAppWithState(inService(), { routes: { "POST /api/modes/end": () => new Promise<Response>(() => {}) } });

    // WHEN the parent ends the sieste
    await press("Terminer la sieste");
    await press("Terminer");

    // THEN the change that follows is its own
    expect(isOwnModeChange(Date.now())).toBe(true);
  });

  it("accepting the failure of the camera is not a mode action", async () => {
    // GIVEN a camera in failure
    await renderAppWithState(makeState({ camera: { status: "failed" } }), {
      routes: { "POST /api/camera/accept-failure": { body: makeState() } },
    });

    // WHEN the parent accepts
    await press("J'ai compris");

    // THEN the mode did not change by this device's hand: nothing is noted
    expect(isOwnModeChange(Date.now())).toBe(false);
  });

  it("refused actions are greyed with their reason", async () => {
    // GIVEN a babyphone in the surveillance whose sieste is refused (the micro is out of order)
    await renderAppWithState(
      inService({ mode: "silent", service: "silent", sieste_blocked_by: ["mic_not_ok", "no_recipient"] }),
    );

    // THEN the button is greyed, with the text of the first reason, which the button points to
    const button = await screen.findByRole("button", { name: "Lancer la Sieste" });
    expect(button).toBeDisabled();
    const reason = screen.getByText(/Le micro ne marche pas/);
    expect(button).toHaveAccessibleDescription(reason.textContent ?? "");
    expect(screen.queryByText(/Aucun appareil ne reçoit les alertes/)).not.toBeInTheDocument();
    // AND the end of the surveillance is still possible
    expect(screen.getByRole("button", { name: "Terminer la surveillance" })).toBeEnabled();
  });

  it("the surveillance is greyed with its reason in a sieste", async () => {
    // GIVEN a babyphone in the sieste whose surveillance is refused (maintenance)
    await renderAppWithState(inService({ silent_blocked_by: ["maintenance"] }));

    // THEN the button is greyed, with the reason
    expect(await screen.findByRole("button", { name: "Lancer la Surveillance" })).toBeDisabled();
    expect(screen.getAllByText("Le babyphone est en maintenance.").length).toBeGreaterThan(0);
  });

  it("a babyphone in maintenance cannot be ended, and says why", async () => {
    // GIVEN a babyphone in maintenance that keeps its sieste
    await renderAppWithState(inService({ mode: "maintenance" }));

    // THEN "Terminer la sieste" is greyed, and the button points to the reason that is written under it
    const button = await screen.findByRole("button", { name: "Terminer la sieste" });
    expect(button).toBeDisabled();
    expect(screen.getByText("Le babyphone est en maintenance.")).toBeInTheDocument();
    expect(button).toHaveAccessibleDescription("Le babyphone est en maintenance.");
  });

  it("a silent babyphone greys the state with its age", async () => {
    // GIVEN a stream that said nothing for 45 s, and a state kept from before
    vi.useFakeTimers();
    streamIs({ status: "silent", lastMessageAt: Date.now() - 45_000, reachedSinceOpening: true });
    await renderAppWithState(inService());

    // THEN the state is shown, greyed, with the age of the last news
    const state = screen.getByRole("region", { name: "État du babyphone" });
    expect(state).toHaveAttribute("data-stale", "true");
    expect(within(state).getByRole("heading", { level: 2, name: "Sieste" })).toBeInTheDocument();
    expect(screen.getByText("Dernière nouvelle il y a 45 s")).toBeInTheDocument();

    // WHEN 15 s pass
    await act(async () => {
      await vi.advanceTimersByTimeAsync(15_000);
    });

    // THEN the age grows with the time, and it is not in a live region (it ticks every second: a screen reader would
    // read it out each time; the cut itself is announced by the banners)
    const age = screen.getByText("Dernière nouvelle il y a 1 min");
    expect(age).toBeInTheDocument();
    expect(age.closest("[role='status'], [role='alert'], [aria-live]")).toBeNull();
  });

  it("a babyphone that speaks is not greyed", async () => {
    // GIVEN a live stream
    streamIs({ status: "live", lastMessageAt: Date.now(), reachedSinceOpening: true });
    await renderAppWithState(inService());

    // THEN the state is not greyed, and no age is shown
    expect(await screen.findByRole("region", { name: "État du babyphone" })).not.toHaveAttribute("data-stale", "true");
    expect(screen.queryByText(/Dernière nouvelle/)).not.toBeInTheDocument();
  });

  it("a silent babyphone that was never heard shows no age", async () => {
    // GIVEN a stream that never brought a message
    streamIs({ status: "silent", lastMessageAt: null, reachedSinceOpening: false });
    await renderAppWithState(inService());

    // THEN the state is greyed, with no age to give
    expect(await screen.findByRole("region", { name: "État du babyphone" })).toHaveAttribute("data-stale", "true");
    expect(screen.queryByText(/Dernière nouvelle/)).not.toBeInTheDocument();
  });

  it("a babyphone that is being reached again greys the state, with its age, and says it reconnects", async () => {
    // GIVEN a stream whose clock restarted (the app came back to the front after a long time): it waits for a message,
    // and the state in the cache is the one of 90 s ago
    vi.useFakeTimers();
    streamIs({ status: "connecting", lastMessageAt: Date.now() - 90_000, reachedSinceOpening: true });
    await renderAppWithState(inService());

    // THEN the state is shown greyed, as an old one, with its age and the word that the app reconnects
    const state = screen.getByRole("region", { name: "État du babyphone" });
    expect(state).toHaveAttribute("data-stale", "true");
    expect(within(state).getByRole("heading", { level: 2, name: "Sieste" })).toBeInTheDocument();
    expect(screen.getByText("Dernière nouvelle il y a 1 min 30")).toBeInTheDocument();
    expect(screen.getByText("Reconnexion…")).toBeInTheDocument();
  });

  it("writes the age of an old state in hours", async () => {
    // GIVEN an app that comes back to the front after 8 h 05 min (the last news is that old)
    vi.useFakeTimers();
    streamIs({ status: "connecting", lastMessageAt: Date.now() - 29_100_000, reachedSinceOpening: true });
    await renderAppWithState(inService());

    // THEN the age is in hours, not in 485 minutes
    expect(screen.getByText("Dernière nouvelle il y a 8 h 05")).toBeInTheDocument();
  });

  it("a silent babyphone does not say that it reconnects: the banner says it does not answer", async () => {
    // GIVEN a stream that said nothing for 45 s
    streamIs({ status: "silent", lastMessageAt: Date.now() - 45_000, reachedSinceOpening: true });
    await renderAppWithState(inService());

    // THEN the age is there, and no "Reconnexion…" next to the message of the banner
    expect(await screen.findByText("Dernière nouvelle il y a 45 s")).toBeInTheDocument();
    expect(screen.queryByText("Reconnexion…")).not.toBeInTheDocument();
  });

  it("a stream that is connecting for the first time is not an old state", async () => {
    // GIVEN the app that just opened: the stream waits for its first message, and the state was just read
    streamIs({ status: "connecting", lastMessageAt: null, reachedSinceOpening: false });
    await renderAppWithState(inService());

    // THEN the state is not greyed, no age is given and nothing says that it reconnects
    expect(await screen.findByRole("region", { name: "État du babyphone" })).not.toHaveAttribute("data-stale", "true");
    expect(screen.queryByText(/Dernière nouvelle/)).not.toBeInTheDocument();
    expect(screen.queryByText("Reconnexion…")).not.toBeInTheDocument();
  });

  it("with no state yet, the screen says it is connecting, not a blank", async () => {
    // GIVEN an app opened with nothing in the cache, whose first read has not come back
    await renderAppWithState(null, { routes: { "GET /api/state": () => new Promise<Response>(() => {}) } });

    // THEN the screen has its title and says that it connects
    expect(screen.getByRole("heading", { level: 1, name: "État" })).toBeInTheDocument();
    expect(screen.getByText("Connexion au babyphone…")).toBeInTheDocument();
  });

  it("with no state and a first read that failed, the screen says the state is unknown", async () => {
    // GIVEN an app opened with nothing in the cache, whose first read failed
    await renderAppWithState(null, { routes: { "GET /api/state": { status: 500 } } });

    // THEN the screen says that the state is not known, instead of staying on a loading
    expect(await screen.findByText("L'état du babyphone n'est pas connu.")).toBeInTheDocument();
    expect(screen.queryByText("Connexion au babyphone…")).not.toBeInTheDocument();
  });

  it("a wide screen has the live pane: no second 'Voir le live'", async () => {
    // GIVEN a tablet, the babyphone out of service (the live pane offers "Voir le live")
    await renderAppWithState(outOfService(), { wide: true });

    // THEN the state does not offer the live a second time (it is the button of the pane)
    expect(await screen.findByRole("heading", { level: 2, name: "Mise en place" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Voir le live" })).toHaveLength(1);
    expect(screen.queryByRole("link", { name: "Voir le live" })).not.toBeInTheDocument();
  });
});

/** The text of the indicators, in their order on the screen. */
function indicatorTexts(): (string | null)[] {
  const list = screen.getByRole("list", { name: "Indicateurs du babyphone" });
  return within(list)
    .getAllByRole("listitem")
    .map((item) => item.textContent);
}

describe("StatusScreen, the health of the babyphone", () => {
  // In the time zone of the machine, so that the times on the screen are the same everywhere.
  const NOW = new Date(2026, 11, 29, 14, 32, 30);

  /** Opens the screen at 14:32:30, under fake timers. */
  async function openAt(overrides: Parameters<typeof makeState>[0] = {}) {
    vi.useFakeTimers();
    vi.setSystemTime(NOW);
    return renderAppWithState(makeState(overrides));
  }

  async function wait(ms: number): Promise<void> {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms);
    });
  }

  it.each([
    ["ok", "✓ IA : active", "good"],
    ["failed", "⚠ IA : arrêtée", "bad"],
    ["unknown", "? IA : inconnue", "unknown"],
  ] as const)("shows the detection (%s) between the micro and the camera", async (status, text, level) => {
    // GIVEN / WHEN
    await openAt({ detection: { status } });

    // THEN
    expect(indicatorTexts()).toEqual(["✓ Micro : ok", text, "✓ Caméra : ok", "✓ Réseau : ok"]);
    expect(screen.getByText("IA : " + text.split(": ")[1])).toHaveAttribute("data-level", level);
  });

  it("shows the climate with the time of its measure", async () => {
    // GIVEN a measure that is 30 s old at 14:32:30
    await openAt({ climate: { age_s: 30 } });

    // THEN
    expect(screen.getByText(/19,4 °C/)).toHaveAttribute("data-level", "green");
    expect(screen.getByText(/48 %/)).toHaveAttribute("data-level", "green");
    expect(screen.getByText("mesuré à 14:32")).toBeInTheDocument();
    expect(screen.queryByText("Capteur indisponible")).not.toBeInTheDocument();

    // AND 2 min later, with no new message, the time of the measure has not moved
    await wait(120_000);
    expect(screen.getByText("mesuré à 14:32")).toBeInTheDocument();
  });

  it("says that the sensor is unavailable", async () => {
    // GIVEN no recent measure
    await openAt({
      climate: { temperature_c: null, temperature_level: null, humidity: null, humidity_level: null, age_s: null },
    });

    // THEN
    expect(screen.getByText("Capteur indisponible")).toBeInTheDocument();
    expect(screen.queryByText(/mesuré/)).not.toBeInTheDocument();
  });

  it("says the age of the last image only when the image stopped, and counts it by itself", async () => {
    // GIVEN a camera whose last image was 40 s old when the message came
    await openAt({ camera: { status: "failed", last_image_age_s: 40.6 } });
    expect(screen.getByText("Dernière image il y a 40 s").closest("li")).toHaveTextContent("Caméra : en panne");

    // WHEN 25 s pass with no new message
    await wait(25_000);

    // THEN
    expect(screen.getByText("Dernière image il y a 1 min 5")).toBeInTheDocument();
  });

  it("says nothing of the last image while the images arrive", async () => {
    // GIVEN / WHEN
    await openAt({ camera: { last_image_age_s: null } });

    // THEN
    expect(screen.queryByText(/Dernière image/)).not.toBeInTheDocument();
  });

  it.each([
    ["detection", "Détection relancée à 14:10"],
    ["sending", "Notifications relancées à 14:10"],
    ["camera", "Caméra relancée à 14:10"],
  ] as const)("says what was repaired last: %s", async (part, text) => {
    // GIVEN a part that works again for 22 min 30
    await openAt({ last_repaired: { part, age_s: 1350 } });

    // THEN
    expect(screen.getByText(text)).toBeInTheDocument();

    // AND 2 min later, with no new message, the time of the repair has not moved
    await wait(120_000);
    expect(screen.getByText(text)).toBeInTheDocument();
  });

  it.each([
    ["detection", { detection: { status: "failed" } }],
    ["sending", { sending: { status: "failed" } }],
    ["camera", { camera: { status: "failed" } }],
  ] as const)("says no repair of a part that fails again: %s", async (part, failed) => {
    // GIVEN a part that was repaired, and is failed again
    await openAt({ ...failed, last_repaired: { part, age_s: 1350 } });

    // THEN
    expect(screen.queryByText(/relancée/)).not.toBeInTheDocument();
  });

  it("still says a repair while another part fails", async () => {
    // GIVEN a camera that was repaired, and a detection that is stopped
    await openAt({ detection: { status: "failed" }, last_repaired: { part: "camera", age_s: 1350 } });

    // THEN
    expect(screen.getByText("Caméra relancée à 14:10")).toBeInTheDocument();
  });

  it.each([[null], [{ part: "mic", age_s: 1350 }]] as const)("says no repair: %j", async (last_repaired) => {
    // GIVEN nothing repaired, or the micro, which the babyphone never gives
    await openAt({ last_repaired });

    // THEN
    expect(screen.queryByText(/relancée/)).not.toBeInTheDocument();
  });

  it.each([
    [false, 1],
    [true, 0],
  ])("says that the clock is not set (synced: %s)", async (clock_synced, count) => {
    // GIVEN / WHEN
    await openAt({ clock_synced });

    // THEN
    expect(screen.queryAllByText("Le babyphone n'est pas encore à l'heure")).toHaveLength(count);
  });

  it("writes the temperature of the babyphone at the bottom", async () => {
    // GIVEN a board at 52 °C
    await openAt();

    // THEN it is the last thing of the state, with no warning
    const state = screen.getByRole("region", { name: "État du babyphone" });
    expect(state.lastElementChild).toHaveTextContent("Babyphone : 52 °C");
    expect(screen.queryByText("Le babyphone chauffe trop")).not.toBeInTheDocument();
  });

  it("warns instead when the babyphone is too hot", async () => {
    // GIVEN a board at 82 °C
    await openAt({ board: { temperature_c: 82, hot: true } });

    // THEN the warning replaces the line
    const warning = screen.getByRole("region", { name: "Babyphone" });
    expect(within(warning).getByText("Le babyphone chauffe trop")).toBeInTheDocument();
    expect(warning).toHaveTextContent(
      "82 °C : il ralentit. Dégage ses aérations et éloigne-le de toute source de chaleur.",
    );
    expect(screen.queryByText(/Babyphone :/)).not.toBeInTheDocument();
  });

  it("says nothing of the board without a measure", async () => {
    // GIVEN / WHEN
    await openAt({ board: { temperature_c: null, hot: false } });

    // THEN
    expect(screen.queryByText(/Babyphone :|chauffe/)).not.toBeInTheDocument();
  });
});

describe("StatusScreen, the warnings of a failure", () => {
  it("shows them all, the micro first, and the restart", async () => {
    // GIVEN everything failing
    await renderAppWithState(
      inService({
        mic: { status: "silent", warning: "failed" },
        detection: { status: "failed", warning: "failed" },
        network: { internet_lost: true },
        sending: { status: "failed", warning: "failed" },
        camera: { status: "failed" },
        reboot_allowed: true,
      }),
    );

    // THEN each has its section, before the one of the camera, and the button follows them
    const names = screen.getAllByRole("region").map((region) => region.getAttribute("aria-label"));
    expect(names.slice(names.indexOf("Micro"))).toEqual([
      "Micro",
      "Détection",
      "Internet",
      "Envoi des notifications",
      "Caméra",
    ]);
    expect(screen.getByRole("region", { name: "Détection" })).toHaveTextContent("La détection est en panne.");
    expect(screen.getByRole("region", { name: "Internet" })).toHaveTextContent("Le babyphone n'a pas internet.");
    expect(screen.getByRole("region", { name: "Envoi des notifications" })).toHaveTextContent(
      "Les alertes ne partent plus.",
    );
    const camera = screen.getByRole("region", { name: "Caméra" });
    expect(camera).not.toHaveTextContent("Les alertes continuent.");
    const button = screen.getByRole("button", { name: "Redémarrer le babyphone" });
    expect(camera.compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING).not.toBe(0);
  });

  it.each<[string, Parameters<typeof makeState>[0]]>([
    ["starting", { mode: "starting" }],
    ["setup", { mode: "setup", service: "none" }],
    ["countdown", { mode: "countdown" }],
    ["silent", { mode: "silent", service: "silent" }],
    ["maintenance", { mode: "maintenance" }],
    ["no recipient", { recipients: [] }],
    ["an invalid subscription", { recipients: [makePhone({ subscription_valid: false })] }],
  ])("does not say under the camera that the alerts go on: %s", async (_case, overrides) => {
    // GIVEN no alert that could leave
    await renderAppWithState(inService({ camera: { status: "failed" }, ...overrides }));

    // THEN
    expect(screen.getByRole("region", { name: "Caméra" })).not.toHaveTextContent("Les alertes continuent.");
  });

  it("does not say under the camera that the alerts go on while the state may be an old one", async () => {
    // GIVEN the app waiting again for a message
    streamIs({ status: "connecting", lastMessageAt: Date.now(), reachedSinceOpening: true });

    // WHEN
    await renderAppWithState(inService({ camera: { status: "failed" } }));

    // THEN
    expect(screen.getByRole("region", { name: "Caméra" })).not.toHaveTextContent("Les alertes continuent.");
  });

  it("says that cries may be missed for a micro that often stops, and offers the test", async () => {
    // GIVEN
    await renderAppWithState(inService({ mic: { warning: "unstable" }, camera: { status: "failed" } }));

    // THEN
    const micro = screen.getByRole("region", { name: "Micro" });
    expect(micro).toHaveTextContent("Des pleurs peuvent être manqués");
    expect(micro).toHaveTextContent("Le micro s'arrête souvent.");
    expect(within(micro).getByRole("button", { name: "Refaire le test" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Caméra" })).toHaveTextContent("Les alertes continuent.");
  });
});
