import { QueryClient } from "@tanstack/react-query";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import type { StateOut } from "../api/generated";
import { WIDE_QUERY } from "../components/useMediaQuery.ts";
import { fakeApi, type FakeRoute } from "../test/fakeApi.ts";
import { pairing, provideOpening } from "../services.ts";
import { stubLive } from "../test/fakeLive.ts";
import { stubMatchMedia } from "../test/fakeMatchMedia.ts";
import { stubDocumentVisibility } from "../test/fakePage.ts";
import { renderApp } from "../test/renderApp.tsx";
import { makeNetworks, makePreferences, makeState } from "../test/stateFixture.ts";

/** The babyphone in the Sieste: in service, whatever it shows. */
const IN_SERVICE = makeState({ mode: "sieste", service: "sieste" });

/**
 * Renders the app on `path`, on a screen that is narrow (a phone) unless `wide` says it is a tablet or a PC, with the
 * state in the cache as the stream would have written it (the setup, nothing launched, unless `state` says otherwise).
 * The live connects to nothing: `live` lists its connections, and `play()` of the video does nothing (jsdom plays no
 * video). `screen` moves the size of the screen in the middle of the test. `routes` is what the babyphone answers
 * besides the live.
 */
async function renderAt(
  path: string,
  options: { wide?: boolean; state?: StateOut; routes?: Record<string, FakeRoute> } = {},
) {
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
  const screenSize = stubMatchMedia({ [WIDE_QUERY]: options.wide ?? false });
  // The fake live comes first: it sets the address of the client, which is part of the key of the state in the cache.
  const live = stubLive({ "GET /api/networks": { body: makeNetworks() }, ...options.routes });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  queryClient.setQueryData(getStateQueryKey(), options.state ?? makeState());
  const { router } = await renderApp(path, { queryClient });
  return { router, queryClient, live, screenSize };
}

/** The parent goes to another address of the app. */
async function goTo(
  router: Awaited<ReturnType<typeof renderAt>>["router"],
  to: "/" | "/live" | "/phones",
): Promise<void> {
  await act(async () => {
    await router.navigate({ to });
  });
}

afterEach(() => {
  vi.restoreAllMocks();
});

/** Each path of the app, with the provisional title of its screen. */
const SCREENS = [
  ["/", "État"],
  ["/live", "Live"],
  ["/setup", "Mise en place"],
  ["/phones", "Appareils"],
  ["/settings", "Réglages"],
  ["/welcome", "Bienvenue"],
] as const;

describe("the routes", () => {
  it.each(SCREENS)("each path shows its screen: %s", async (path, title) => {
    // GIVEN the app, and a babyphone that gives its settings (the settings screen reads them)
    // WHEN it opens on a path
    await renderAt(path, { routes: { "GET /api/preferences": { body: makePreferences() } } });

    // THEN the screen of that path shows its title, and only that one
    expect(await screen.findByRole("heading", { level: 1, name: title })).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  });

  it.each([
    ["no step", "/setup"],
    ["a value that is not a step", "/setup?step=x"],
  ])("setup step defaults to framing and ignores an unknown value: %s", async (_case, path) => {
    // GIVEN / WHEN the setup screen opens on an address with no step, or a wrong one
    const { router } = await renderAt(path);
    await screen.findByRole("heading", { name: "Mise en place" });

    // THEN the step is the framing
    expect(router.state.matches.at(-1)?.search).toEqual({ step: "framing" });
  });

  it("setup step keeps a known value", async () => {
    // GIVEN / WHEN the setup screen opens on the microphone step
    const { router } = await renderAt("/setup?step=mic");
    await screen.findByRole("heading", { name: "Mise en place" });

    // THEN the step is the microphone
    expect(router.state.matches.at(-1)?.search).toEqual({ step: "mic" });
  });
});

describe("a screen that fails", () => {
  it("is replaced by the French screen of the error, not the text of the router", async () => {
    // GIVEN a babyphone whose state makes the phones screen fail to render (a list that is not a list)
    vi.spyOn(console, "error").mockImplementation(() => {});
    const broken = { ...makeState(), recipients: null } as unknown as StateOut;

    // WHEN the parent opens the phones
    await renderAt("/phones", { state: broken });

    // THEN the screen says that something went wrong, in French, and offers to reload
    expect(await screen.findByText("Un problème est survenu.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Recharger" })).toBeInTheDocument();
    expect(screen.queryByText(/Something went wrong/i)).not.toBeInTheDocument();
  });
});

describe("the nav bar", () => {
  it("the nav bar links to the four main screens", async () => {
    // GIVEN / WHEN the app is open
    await renderAt("/");

    // THEN the nav bar links to the four main screens, in order
    const nav = await screen.findByRole("navigation");
    const links = within(nav).getAllByRole("link");
    expect(links.map((link) => [link.textContent, link.getAttribute("href")])).toEqual([
      ["État", "/"],
      ["Live", "/live"],
      ["Appareils", "/phones"],
      ["Réglages", "/settings"],
    ]);
  });

  it("the nav bar marks the current screen only", async () => {
    // GIVEN / WHEN the app is open on the live
    await renderAt("/live");

    // THEN only the link of the live is the current page (the state link is not, though "/" starts every path)
    const nav = await screen.findByRole("navigation");
    expect(within(nav).getByRole("link", { name: "Live" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "État" })).not.toHaveAttribute("aria-current");
  });
});

describe("the welcome screen", () => {
  afterEach(() => {
    localStorage.clear();
  });

  it("has no nav bar: the first launch is a guided flow", async () => {
    // GIVEN / WHEN the app opens on the first launch
    await renderAt("/welcome");
    await screen.findByRole("heading", { level: 1, name: "Bienvenue" });

    // THEN the nav bar is not there (the flow has its own way out), and the header is
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
    expect(screen.getByText("Marmotte")).toBeInTheDocument();
  });

  /** The parent ends the first launch of a device that has just been paired: "Plus tard". */
  async function finishWelcome(): Promise<void> {
    await screen.findByRole("heading", { level: 1, name: "Bienvenue" });
    act(() => pairing.markPaired());
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Plus tard" }));
    });
  }

  it("has the nav bar back once the flow is over", async () => {
    // GIVEN the first launch, with a babyphone that has nothing launched
    const { router } = await renderAt("/welcome", { routes: { "GET /api/state": { body: makeState() } } });

    // WHEN the parent goes through it
    await finishWelcome();

    // THEN the app is on the state screen, with its nav bar, and the first launch is remembered
    expect(await screen.findByRole("heading", { level: 1, name: "État" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
    expect(screen.getByRole("navigation")).toBeInTheDocument();
    expect(localStorage.getItem("marmotte.welcomeDone")).toBe("true");
  });

  it("an opening that fails at the end of the flow is logged", async () => {
    // GIVEN the first launch, and an opening that fails (the router could not move)
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    await renderAt("/welcome");
    provideOpening({ open: () => Promise.reject(new Error("router down")) });

    // WHEN the parent goes through it
    await finishWelcome();

    // THEN the failure is logged, and the welcome did not break
    expect(error).toHaveBeenCalledWith("The opening of the app failed.", expect.any(Error));
  });

  it("the end of the flow applies the opening: the live when the babyphone is in service", async () => {
    // GIVEN the first launch, with a babyphone in the sieste
    const { router } = await renderAt("/welcome", { routes: { "GET /api/state": { body: IN_SERVICE } } });

    // WHEN the parent goes through it
    await finishWelcome();

    // THEN the app is on the live, and Back does not return to the welcome
    expect(await screen.findByRole("heading", { level: 1, name: "Live" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/live");
    expect(router.history.canGoBack()).toBe(false);
  });
});

describe("the pairing in the first launch", () => {
  afterEach(() => {
    localStorage.clear();
    pairing.markPaired();
    vi.restoreAllMocks();
  });

  it("an unpaired device joins the nest, then reaches the app", async () => {
    // GIVEN a removed device on the first launch, the babyphone letting it in with an invitation
    vi.spyOn(pairing, "wasPaired").mockReturnValue(false);
    pairing.markUnpaired();
    const routes = {
      "GET /api/state": { body: makeState() },
      "GET /api/pairing": { body: { nest_exists: true, setup_open: false } },
      "POST /api/pairing/join": { status: 201, body: { phone_id: 2, receives_alerts: false } },
    };
    const { router } = await renderAt("/welcome", { routes });
    vi.stubGlobal("fetch", fakeApi(routes));
    fireEvent.click(screen.getByRole("button", { name: "Continuer sans installer" }));
    await screen.findByRole("heading", { name: "Rejoindre le nid" });

    // WHEN
    for (const [label, value] of [
      ["Nom du nid", "Test burrow"],
      ["Code de sécurité", "code secret"],
      ["Code d'invitation", "ABC234"],
    ]) {
      fireEvent.change(screen.getByLabelText(label), { target: { value } });
    }
    fireEvent.click(screen.getByRole("button", { name: "Rejoindre" }));
    fireEvent.click(await screen.findByRole("button", { name: "Plus tard" }));

    // THEN
    expect(await screen.findByRole("heading", { level: 1, name: "État" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
    vi.unstubAllGlobals();
  });
});

describe("the live in the layout of the state and the live", () => {
  it.each([["/"], ["/live"]])("wide screen shows the state and the live side by side: %s", async (path) => {
    // GIVEN a tablet or a PC, the babyphone in the Sieste
    // WHEN the app opens on the path
    await renderAt(path, { wide: true, state: IN_SERVICE });

    // THEN the state and the live are both on the screen, the live in a pane of its own
    expect(await screen.findByRole("heading", { level: 1, name: "État" })).toBeInTheDocument();
    const pane = screen.getByRole("region", { name: "Live" });
    expect(pane.querySelector("video")).not.toBeNull();
  });

  it("narrow / runs no live", async () => {
    // GIVEN a phone, the babyphone in the Sieste
    // WHEN the app opens on the state
    const { live } = await renderAt("/", { state: IN_SERVICE });

    // THEN only the state is shown, and no live is opened
    expect(await screen.findByRole("heading", { level: 1, name: "État" })).toBeInTheDocument();
    expect(document.querySelector("video")).toBeNull();
    expect(live.connections).toHaveLength(0);
  });

  it("narrow /live shows the live alone, in service or not", async () => {
    // GIVEN a phone, the babyphone not in service (the setup)
    // WHEN the app opens on the live (an alert was touched)
    const { live } = await renderAt("/live");

    // THEN the live is shown alone, and opened
    expect(await screen.findByRole("heading", { level: 1, name: "Live" })).toBeInTheDocument();
    expect(document.querySelector("video")).not.toBeNull();
    expect(screen.queryByRole("heading", { name: "État" })).not.toBeInTheDocument();
    expect(live.connections).toHaveLength(1);
  });

  it("wide / runs the live in service and offers it otherwise: in service", async () => {
    // GIVEN a tablet, the babyphone in the Sieste
    // WHEN the app opens on the state
    const inService = await renderAt("/", { wide: true, state: IN_SERVICE });
    await screen.findByRole("heading", { name: "État" });

    // THEN the live runs by itself
    expect(inService.live.connections).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Voir le live" })).not.toBeInTheDocument();
  });

  it("wide / runs the live in service and offers it otherwise: out of service", async () => {
    // GIVEN a tablet, the babyphone in the setup
    const { live } = await renderAt("/", { wide: true });
    await screen.findByRole("heading", { name: "État" });

    // THEN the live pane offers the live, and nothing is open
    const pane = screen.getByRole("region", { name: "Live" });
    expect(pane.querySelector("video")).toBeNull();
    expect(live.connections).toHaveLength(0);

    // WHEN the parent touches "Voir le live"
    fireEvent.click(within(pane).getByRole("button", { name: "Voir le live" }));

    // THEN the live opens, in the same pane
    expect(live.connections).toHaveLength(1);
    expect(pane.querySelector("video")).not.toBeNull();
    expect(screen.queryByRole("button", { name: "Voir le live" })).not.toBeInTheDocument();
  });

  it("wide / keeps the live that the service started when the service ends elsewhere", async () => {
    // GIVEN a tablet showing the live of a babyphone in the Sieste, started by itself
    const { live, queryClient } = await renderAt("/", { wide: true, state: IN_SERVICE });
    await screen.findByRole("heading", { name: "État" });
    expect(live.connections).toHaveLength(1);

    // WHEN another device ends the Sieste (the stream brings a state out of service)
    act(() => {
      queryClient.setQueryData(getStateQueryKey(), makeState());
    });

    // THEN the live goes on, whatever happens elsewhere: the same connection, still open, and no "Voir le live"
    expect(await screen.findByRole("heading", { name: "État" })).toBeInTheDocument();
    expect(live.connections).toHaveLength(1);
    expect(live.connections[0]!.closed).toBe(false);
    expect(screen.queryByRole("button", { name: "Voir le live" })).not.toBeInTheDocument();
  });

  it("wide / keeps the live that a service started later, when that service ends", async () => {
    // GIVEN a tablet on the state, the babyphone not in service: the live is only offered
    const { live, queryClient } = await renderAt("/", { wide: true });
    await screen.findByRole("button", { name: "Voir le live" });

    // WHEN another device starts the Sieste, and then ends it
    act(() => {
      queryClient.setQueryData(getStateQueryKey(), IN_SERVICE);
    });
    await waitFor(() => expect(live.connections).toHaveLength(1));
    act(() => {
      queryClient.setQueryData(getStateQueryKey(), makeState());
    });

    // THEN the live that started by itself is kept
    expect(await screen.findByRole("heading", { name: "État" })).toBeInTheDocument();
    expect(live.connections).toHaveLength(1);
    expect(live.connections[0]!.closed).toBe(false);
    expect(screen.queryByRole("button", { name: "Voir le live" })).not.toBeInTheDocument();
  });

  it("wide screen keeps the same live from / to /live", async () => {
    // GIVEN a tablet showing the live of a babyphone in the Sieste, on the state
    const { live, router } = await renderAt("/", { wide: true, state: IN_SERVICE });
    await screen.findByRole("heading", { name: "État" });
    const video = document.querySelector("video");
    expect(live.connections).toHaveLength(1);

    // WHEN the parent goes to the live
    await goTo(router, "/live");

    // THEN it is the same live: the same connection, still open, in the same video element
    expect(live.connections).toHaveLength(1);
    expect(live.connections[0]!.closed).toBe(false);
    expect(document.querySelector("video")).toBe(video);

    // AND back to the state
    await goTo(router, "/");
    expect(live.connections).toHaveLength(1);
    expect(live.connections[0]!.closed).toBe(false);
  });

  it("wide screen keeps the live from /live to / even out of service", async () => {
    // GIVEN a tablet on the live, the babyphone not in service
    const { live, router } = await renderAt("/live", { wide: true });
    await screen.findByRole("heading", { name: "État" });
    expect(live.connections).toHaveLength(1);

    // WHEN the parent goes to the state (it looks the same on this screen)
    await goTo(router, "/");

    // THEN the live goes on: the same connection, still open, and no "Voir le live" to touch
    expect(live.connections).toHaveLength(1);
    expect(live.connections[0]!.closed).toBe(false);
    expect(screen.queryByRole("button", { name: "Voir le live" })).not.toBeInTheDocument();
  });

  it("a phone that went from /live to / does not get the live when the screen becomes wide", async () => {
    // GIVEN a narrow screen, where the live was shown and left for the state (the live is closed there)
    const { live, router, screenSize } = await renderAt("/live");
    await screen.findByRole("heading", { name: "Live" });
    await goTo(router, "/");
    expect(live.connections[0]!.closed).toBe(true);

    // WHEN the screen becomes wide (a window enlarged), out of service
    act(() => {
      screenSize.set(WIDE_QUERY, true);
    });

    // THEN the live is not opened by what the parent did on a narrow screen: it is offered, as on any wide state
    expect(await screen.findByRole("button", { name: "Voir le live" })).toBeInTheDocument();
    expect(live.connections).toHaveLength(1);
  });

  it("wide screen leaving /live for /phones still closes the live", async () => {
    // GIVEN a tablet that went from the live to the state, out of service
    const { live, router } = await renderAt("/live", { wide: true });
    await screen.findByRole("heading", { name: "État" });
    await goTo(router, "/");

    // WHEN the parent leaves for the phones
    await goTo(router, "/phones");

    // THEN the live is closed
    expect(live.connections[0]!.closed).toBe(true);
  });

  it("wide /live runs the live even when the babyphone is not in service", async () => {
    // GIVEN a tablet, the babyphone in the setup
    // WHEN the app opens on the live
    const { live } = await renderAt("/live", { wide: true });
    await screen.findByRole("heading", { name: "État" });

    // THEN the live runs, with no need to touch anything
    expect(live.connections).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Voir le live" })).not.toBeInTheDocument();
  });

  it("narrow: leaving /live for the state closes the live", async () => {
    // GIVEN a phone on the live
    const { live, router } = await renderAt("/live");
    await screen.findByRole("heading", { name: "Live" });
    expect(live.connections).toHaveLength(1);

    // WHEN the parent goes back to the state
    await goTo(router, "/");

    // THEN the live is closed
    expect(await screen.findByRole("heading", { name: "État" })).toBeInTheDocument();
    expect(live.connections[0]!.closed).toBe(true);
  });

  it("leaving to /phones closes the live", async () => {
    // GIVEN a tablet showing the live
    const { live, router } = await renderAt("/", { wide: true, state: IN_SERVICE });
    await screen.findByRole("heading", { name: "État" });
    expect(live.connections).toHaveLength(1);

    // WHEN the parent goes to the phones
    await goTo(router, "/phones");

    // THEN the live is closed, and the live pane is gone
    expect(await screen.findByRole("heading", { name: "Appareils" })).toBeInTheDocument();
    expect(live.connections[0]!.closed).toBe(true);
    expect(document.querySelector("video")).toBeNull();
  });

  it("hiding the app closes the live and showing it reopens", async () => {
    // GIVEN a phone on the live, in front
    const page = stubDocumentVisibility();
    const { live } = await renderAt("/live");
    await screen.findByRole("heading", { name: "Live" });
    expect(live.connections).toHaveLength(1);

    // WHEN the app goes to the background
    act(() => {
      page.hide();
    });

    // THEN the live is closed
    expect(live.connections[0]!.closed).toBe(true);

    // WHEN the app comes back to the front
    act(() => {
      page.show();
    });

    // THEN a new live opens
    expect(live.connections).toHaveLength(2);
    expect(live.connections[1]!.closed).toBe(false);
  });

  it("closes the live when the screen stops being wide on the state", async () => {
    // GIVEN a tablet showing the live on the state
    const { live, screenSize } = await renderAt("/", { wide: true, state: IN_SERVICE });
    await screen.findByRole("heading", { name: "État" });
    expect(live.connections).toHaveLength(1);

    // WHEN the screen becomes narrow (a window made smaller)
    act(() => {
      screenSize.set(WIDE_QUERY, false);
    });

    // THEN the live is closed, and the state is alone
    expect(live.connections[0]!.closed).toBe(true);
    expect(document.querySelector("video")).toBeNull();
    expect(screen.getByRole("heading", { name: "État" })).toBeInTheDocument();
  });
});
