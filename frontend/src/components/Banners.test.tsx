import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import type { StateOut } from "../api/generated";
import { appUpdate } from "../pwa/update.ts";
import { alarm, alarmPlayer } from "../services.ts";
import { noteOwnModeAction, resetOwnModeActionsForTests } from "../state/ownActions.ts";
import type { StreamSnapshot } from "../state/stateStream.ts";
import { renderAppWithState } from "../test/renderAppWithState.tsx";
import { makePhone, makePreferences, makeState } from "../test/stateFixture.ts";
import { streamBrings, streamIs } from "../test/stream.ts";

/** The babyphone in the sieste, for a parent's phone: in service. */
const SIESTE = makeState({ mode: "sieste", service: "sieste", recipients: [makePhone()] });

/** The babyphone with nothing launched. */
const ENDED = makeState({ recipients: [makePhone()] });

/** The babyphone in the silent surveillance. */
const SILENT = makeState({ mode: "silent", service: "silent", recipients: [makePhone()] });

/**
 * Renders the app on `path` (a phone, unless `wide`), with `state` in the cache as the stream would have written it
 * (the sieste by default, `null`: nothing yet). The babyphone also answers `GET /api/state` with the sieste, and the
 * settings screen its settings. The first launch is over, unless `welcomeDone` is false.
 */
function renderAt(path: string, options: { state?: StateOut | null; wide?: boolean; welcomeDone?: boolean } = {}) {
  return renderAppWithState(options.state === undefined ? SIESTE : options.state, {
    path,
    wide: options.wide,
    welcomeDone: options.welcomeDone,
    routes: { "GET /api/state": { body: SIESTE }, "GET /api/preferences": { body: makePreferences() } },
  });
}

const SILENT_STREAM: StreamSnapshot = { status: "silent", lastMessageAt: 0, reachedSinceOpening: true };

/**
 * Makes the alarm of the app ring (the babyphone has been silent for longer than 2 min, in service), without a sound,
 * and puts it back at the end of the test. `unlocked` says whether the browser lets the player make a sound.
 */
function ringAlarm(unlocked: boolean): void {
  vi.spyOn(alarmPlayer, "start").mockImplementation(() => {});
  vi.spyOn(alarmPlayer, "stop").mockImplementation(() => {});
  vi.spyOn(alarmPlayer, "isUnlocked").mockReturnValue(unlocked);
  const input = {
    reachedSinceOpening: true,
    maintenanceAtLastContact: false,
    visible: true,
    visibleSince: 0,
  };
  act(() => {
    alarm.update({ ...input, lastContactAt: 1, inServiceAtLastContact: true });
  });
  onTestFinished(() => {
    // The babyphone "speaks again" (another last contact) out of service: the alarm is armed again and quiet.
    alarm.update({ ...input, lastContactAt: 2, inServiceAtLastContact: false });
  });
}

beforeEach(() => {
  resetOwnModeActionsForTests();
});

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("the change of the mode made elsewhere", () => {
  it("a change made elsewhere shows a banner and keeps the screen", async () => {
    // GIVEN a parent watching the live of the sieste on a phone
    const { router, queryClient, live } = await renderAt("/live", { state: SIESTE });
    expect(live.connections).toHaveLength(1);
    expect(screen.queryByText("Sieste terminée")).not.toBeInTheDocument();

    // WHEN the other parent ends the sieste (this device did nothing)
    await streamBrings(queryClient, ENDED);

    // THEN a banner says so, the app is still on the live, and the live goes on
    expect(screen.getByText("Sieste terminée")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/live");
    expect(live.connections).toHaveLength(1);
    expect(live.connections[0]!.closed).toBe(false);
    expect(document.querySelector("video")).not.toBeNull();
  });

  it.each([
    ["Sieste lancée", ENDED, SIESTE],
    ["Surveillance lancée", ENDED, SILENT],
    ["Surveillance terminée", SILENT, ENDED],
    ["Sieste lancée", SILENT, SIESTE],
    ["Surveillance lancée", SIESTE, SILENT],
  ])("says « %s » on any screen", async (text, before, after) => {
    // GIVEN a parent on the phones screen
    const { queryClient } = await renderAt("/phones", { state: before });

    // WHEN the mode changes by another hand
    await streamBrings(queryClient, after);

    // THEN the banner says what happened
    expect(screen.getByText(text)).toBeInTheDocument();
  });

  it("an own change shows no banner", async () => {
    // GIVEN a parent who just asked to end the sieste on this device
    const { queryClient } = await renderAt("/", { state: SIESTE });
    noteOwnModeAction(Date.now());

    // WHEN the stream brings the new mode
    await streamBrings(queryClient, ENDED);

    // THEN no banner announces it: the parent did it
    expect(screen.queryByText("Sieste terminée")).not.toBeInTheDocument();
  });

  it("a change is its own by the time it was received, not by the time it is drawn", async () => {
    // GIVEN an action of this device a minute ago, and a state that the stream received 2 s after it
    const { queryClient } = await renderAt("/", { state: SIESTE });
    const actedAt = Date.now() - 60_000;
    noteOwnModeAction(actedAt);

    // WHEN that state is drawn now (late, as a page that was frozen would)
    await streamBrings(queryClient, ENDED, actedAt + 2_000);

    // THEN it is still this device's own change
    expect(screen.queryByText("Sieste terminée")).not.toBeInTheDocument();
  });

  it("a state received after the window of the action is from elsewhere", async () => {
    // GIVEN an action of this device a minute ago, and a state that the stream received 6 s after it
    const { queryClient } = await renderAt("/", { state: SIESTE });
    const actedAt = Date.now() - 60_000;
    noteOwnModeAction(actedAt);

    // WHEN that state is drawn
    await streamBrings(queryClient, ENDED, actedAt + 6_000);

    // THEN it is a change from elsewhere
    expect(screen.getByText("Sieste terminée")).toBeInTheDocument();
  });

  it("an own change clears the banner of an older change from elsewhere", async () => {
    // GIVEN a banner "Sieste terminée" left by the other parent
    const { queryClient } = await renderAt("/", { state: SIESTE });
    await streamBrings(queryClient, ENDED);
    expect(screen.getByText("Sieste terminée")).toBeInTheDocument();

    // WHEN this device launches the surveillance
    noteOwnModeAction(Date.now());
    await streamBrings(queryClient, SILENT);

    // THEN the old banner is gone (it would no longer be true), and no new one shows
    expect(screen.queryByText("Sieste terminée")).not.toBeInTheDocument();
    expect(screen.queryByText("Surveillance lancée")).not.toBeInTheDocument();
  });

  it("the first state is no change, and the banner can be dismissed", async () => {
    // GIVEN an app that opened with nothing in the cache
    const { queryClient } = await renderAt("/", { state: null });

    // WHEN the first state comes
    await streamBrings(queryClient, SIESTE);

    // THEN there is nothing to announce
    expect(screen.queryByText("Sieste lancée")).not.toBeInTheDocument();

    // WHEN the other parent ends it, and the parent dismisses the banner
    await streamBrings(queryClient, ENDED);
    expect(screen.getByText("Sieste terminée")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Fermer" }));

    // THEN it is gone
    expect(screen.queryByText("Sieste terminée")).not.toBeInTheDocument();
  });

  it("the end of the countdown is no news", async () => {
    // GIVEN a countdown that ends
    const { queryClient } = await renderAt("/", {
      state: makeState({ mode: "countdown", service: "sieste", countdown_remaining_s: 1 }),
    });

    // WHEN the stream says the sieste began
    await streamBrings(queryClient, SIESTE);

    // THEN no banner: the service did not change
    expect(screen.queryByText(/Sieste (lancée|terminée)/)).not.toBeInTheDocument();
  });
});

describe("the alarm", () => {
  it("the alarm can be stopped", async () => {
    // GIVEN an alarm that rings, on a browser that allows the sound
    await renderAt("/");
    ringAlarm(true);

    // THEN a large message says that the babyphone does not answer any more, with the way to stop the alarm
    const banner = screen.getByRole("alert");
    expect(banner).toHaveTextContent("Le babyphone ne répond plus depuis 2 min.");
    expect(screen.queryByText("Touche l'écran une fois pour que l'alarme puisse sonner")).not.toBeInTheDocument();

    // WHEN the parent stops it
    act(() => {
      fireEvent.click(screen.getByRole("button", { name: "Arrêter l'alarme" }));
    });

    // THEN the alarm is silenced, and the message is gone
    expect(alarmPlayer.stop).toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Arrêter l'alarme" })).not.toBeInTheDocument();
    expect(alarm.snapshot().silenced).toBe(true);
  });

  it("an alarm that cannot make a sound says how to allow it", async () => {
    // GIVEN an alarm that rings on a page nobody has touched (the browser has not allowed the sound)
    await renderAt("/");
    ringAlarm(false);

    // THEN the message says to touch the screen once
    expect(screen.getByText("Touche l'écran une fois pour que l'alarme puisse sonner")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Arrêter l'alarme" })).toBeInTheDocument();
  });

  it.each(["/", "/live", "/phones", "/settings", "/setup", "/welcome"])("the alarm is on %s", async (path) => {
    // GIVEN the app on a screen
    await renderAt(path, { welcomeDone: path !== "/welcome" });

    // WHEN the alarm rings
    ringAlarm(true);

    // THEN it can be stopped from there
    expect(screen.getByRole("button", { name: "Arrêter l'alarme" })).toBeInTheDocument();
  });

  it("the alarm banner is drawn in the body, outside the shell, over the live of a phone turned sideways", async () => {
    // GIVEN a phone on the live (turned sideways it covers the shell: `position: fixed`, level `--layer-live`)
    await renderAt("/live");

    // WHEN the alarm rings
    ringAlarm(true);

    // THEN the banner is a direct child of the body: no part of the shell can hide it. Its level (`--layer-alarm`,
    // above `--layer-live`) is in the stylesheets, which the tests do not process: it is seen in the browser.
    const banner = screen.getByRole("alert");
    expect(banner.parentElement).toBe(document.body);
    expect(document.querySelector("video")).not.toBeNull();
    expect(screen.getByRole("button", { name: "Arrêter l'alarme" })).toBeInTheDocument();
  });
});

describe("the new version", () => {
  it("the update banner reloads", async () => {
    // GIVEN a new version that waits
    vi.spyOn(appUpdate, "isWaiting").mockReturnValue(true);
    const apply = vi.spyOn(appUpdate, "apply").mockResolvedValue();
    await renderAt("/");

    // THEN a banner offers it
    const banner = screen.getByRole("button", { name: "Nouvelle version : toucher pour recharger" });

    // WHEN the parent touches it
    await act(async () => {
      fireEvent.click(banner);
    });

    // THEN the update is applied
    expect(apply).toHaveBeenCalledTimes(1);
  });

  it("an update that cannot be applied is logged, and the banner stays to be touched again", async () => {
    // GIVEN a new version that waits, and whose application fails (the page does not reload)
    vi.spyOn(appUpdate, "isWaiting").mockReturnValue(true);
    vi.spyOn(appUpdate, "apply").mockRejectedValue(new Error("no worker to tell"));
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    await renderAt("/");

    // WHEN the parent touches the banner
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Nouvelle version : toucher pour recharger" }));
    });

    // THEN the failure is logged (not lost in a promise nobody reads), and the banner is still there
    expect(error).toHaveBeenCalledWith("The new version of the app could not be applied.", expect.any(Error));
    expect(screen.getByRole("button", { name: "Nouvelle version : toucher pour recharger" })).toBeInTheDocument();
  });

  it("no banner when no new version waits", async () => {
    // GIVEN no new version
    vi.spyOn(appUpdate, "isWaiting").mockReturnValue(false);

    // WHEN the app opens
    await renderAt("/");

    // THEN no banner
    expect(screen.queryByRole("button", { name: /Nouvelle version/ })).not.toBeInTheDocument();
  });
});

describe("the connection problem", () => {
  it.each(["/", "/phones", "/settings", "/setup?step=mic"])("is told on %s, once", async (path) => {
    // GIVEN a babyphone that does not answer
    streamIs(SILENT_STREAM);

    // WHEN the app is on a screen with no live
    await renderAt(path);

    // THEN the message of the cut is there once, with its detail
    expect(screen.getAllByText("Le babyphone ne répond pas.")).toHaveLength(1);
    expect(screen.getByText("Es-tu sur le même Wi-Fi que lui ? Est-il branché ?")).toBeInTheDocument();
  });

  it("a device with no network says so", async () => {
    // GIVEN a device that lost its network
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);

    // WHEN the app is on the phones screen
    await renderAt("/phones");

    // THEN the message names the device, not the babyphone
    expect(screen.getByText("Cet appareil n'a plus de réseau.")).toBeInTheDocument();
    expect(screen.queryByText("Le babyphone ne répond pas.")).not.toBeInTheDocument();
  });

  it("nothing is said when all is well", async () => {
    // GIVEN a babyphone that speaks
    streamIs({ status: "live", lastMessageAt: Date.now(), reachedSinceOpening: true });

    // WHEN the app opens
    await renderAt("/phones");

    // THEN no message of a cut
    expect(screen.queryByText(/ne répond pas/)).not.toBeInTheDocument();
    expect(screen.queryByText(/n'a plus de réseau/)).not.toBeInTheDocument();
  });

  it("the banners do not repeat what the live says over its image: /live on a phone", async () => {
    // GIVEN a babyphone that does not answer
    streamIs(SILENT_STREAM);

    // WHEN the app is on the live of a phone
    await renderAt("/live");

    // THEN the message is there once: the live says it over its image
    expect(screen.getAllByText("Le babyphone ne répond pas.")).toHaveLength(1);
    expect(document.querySelector("video")).not.toBeNull();
  });

  it("the banners do not repeat what the live says over its image: the live of a wide screen", async () => {
    // GIVEN a babyphone that does not answer, in service (the live runs by itself on a wide screen)
    streamIs(SILENT_STREAM);

    // WHEN the app is on the state of a tablet
    await renderAt("/", { wide: true, state: SIESTE });

    // THEN the live pane is there, and the message is there once
    expect(document.querySelector("video")).not.toBeNull();
    expect(screen.getAllByText("Le babyphone ne répond pas.")).toHaveLength(1);
  });

  it("a wide screen with no live running has the message in the banners", async () => {
    // GIVEN a babyphone that does not answer, out of service (the live pane offers "Voir le live")
    streamIs(SILENT_STREAM);

    // WHEN the app is on the state of a tablet
    await renderAt("/", { wide: true, state: ENDED });

    // THEN no live is on the screen, and the message is there once (the banners say it)
    expect(document.querySelector("video")).toBeNull();
    expect(screen.getAllByText("Le babyphone ne répond pas.")).toHaveLength(1);
  });

  it("the framing of the setup shows a live: the message is there once", async () => {
    // GIVEN a babyphone that does not answer
    streamIs(SILENT_STREAM);

    // WHEN the app is on the framing of the setup
    await renderAt("/setup?step=framing", { state: ENDED });

    // THEN the live is there, and the message is there once
    expect(document.querySelector("video")).not.toBeNull();
    expect(screen.getAllByText("Le babyphone ne répond pas.")).toHaveLength(1);
  });

  it("leaving the live gives the message back to the banners, once", async () => {
    // GIVEN a babyphone that does not answer, the app on the live
    streamIs(SILENT_STREAM);
    const { router } = await renderAt("/live");
    expect(screen.getAllByText("Le babyphone ne répond pas.")).toHaveLength(1);

    // WHEN the parent goes to the phones
    await act(async () => {
      await router.navigate({ to: "/phones" });
    });

    // THEN the live is gone, and the message is there once (now from the banners)
    expect(document.querySelector("video")).toBeNull();
    expect(screen.getAllByText("Le babyphone ne répond pas.")).toHaveLength(1);
  });
});

describe("the reminder of the notifications", () => {
  it("is on the screens of the app, and not on the first launch", async () => {
    // GIVEN a device whose notifications are not on (the tests have no `Notification`)
    // WHEN the app is on the state
    await renderAt("/");

    // THEN the discreet reminder is there
    expect(screen.getByText(/Les notifications ne sont pas activées sur cet appareil/)).toBeInTheDocument();
  });

  it("is not on the welcome, whose last step is where they are switched on", async () => {
    // GIVEN the first launch
    await renderAt("/welcome", { welcomeDone: false });

    // THEN there is no reminder
    expect(screen.getByRole("heading", { level: 1, name: "Bienvenue" })).toBeInTheDocument();
    expect(screen.queryByText(/Les notifications ne sont pas activées/)).not.toBeInTheDocument();
  });
});
