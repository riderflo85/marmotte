import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { NetworksOut, SavedNetworkOut, StateOut } from "../../api/generated";
import { getStateQueryKey } from "../../api/generated/@tanstack/react-query.gen";
import { joinFailureText, joiningText } from "../../network/joinTexts.ts";
import { PAGE_POLL_MS } from "../../network/poll.ts";
import { type FakeRoute, useFakeApi as fakeApiRoutes } from "../../test/fakeApi.ts";
import { makeNearby } from "../../test/nearbyFixture.ts";
import { makeState } from "../../test/stateFixture.ts";
import { NetworkSettings } from "./NetworkSettings.tsx";

const HOME: SavedNetworkOut = { id: "home", ssid: "Maison", in_use: true };
const OTHER: SavedNetworkOut = { id: "other", ssid: "Voisins", in_use: false };

/** A babyphone whose answer about its networks the test changes; `requests` lists what it was asked to change. */
function babyphone(initial: Partial<NetworksOut> = {}, routes: Record<string, FakeRoute> = {}) {
  const server = {
    networks: { saved: [HOME, OTHER], setup_open: false, joining: null, last_failure: null, ...initial } as NetworksOut,
    requests: [] as string[],
  };
  fakeApiRoutes({
    "GET /api/networks": () => Response.json(server.networks),
    "GET /api/networks/nearby": { body: { networks: [makeNearby()], scanning: false } },
    "POST /api/networks/scan": { status: 202 },
    "POST /api/networks": async (request) => {
      server.requests.push(`add ${await request.text()}`);
      return Response.json({ joining: server.networks.setup_open }, { status: 202 });
    },
    "POST /api/networks/other/remove": () => {
      server.requests.push("remove other");
      server.networks = { ...server.networks, saved: [HOME] };
      return new Response(null, { status: 204 });
    },
    ...routes,
  });
  return server;
}

/** Twice: what React renders at the end of the first `act` (a reading just enabled) starts in the second. */
async function elapse(ms = 10) {
  for (const step of [ms, 10]) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(step);
    });
  }
}

async function renderSection(network: Partial<StateOut["network"]> = { link: "wifi", ssid: "Maison", band: "5" }) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  queryClient.setQueryData(getStateQueryKey(), makeState({ network }));
  render(
    <QueryClientProvider client={queryClient}>
      <NetworkSettings />
    </QueryClientProvider>,
  );
  await elapse();
  return queryClient;
}

async function press(name: string | RegExp) {
  fireEvent.click(screen.getByRole("button", { name }));
  await elapse();
}

/** Opens the dialog, picks the network in range and sends its password. */
async function addLivebox(send: string) {
  await press("Ajouter un réseau");
  await press(/^Livebox-1234/);
  fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: " secret #1 " } });
  await press(send);
}

const line = (ssid: string) => within(screen.getByText(ssid).closest("li")!);

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("NetworkSettings", () => {
  it("lists the networks: the one in use without a button, the others with one", async () => {
    // GIVEN a babyphone on « Maison » in 5 GHz that knows another network
    babyphone();

    // WHEN
    await renderSection();

    // THEN
    expect(screen.getByRole("heading", { name: "Réseaux du babyphone" })).toBeInTheDocument();
    expect(line("Maison").getByText("connecté · 5 GHz")).toBeInTheDocument();
    expect(line("Maison").getByText("Le babyphone utilise ce réseau : il le garde.")).toBeInTheDocument();
    expect(line("Maison").queryByRole("button")).not.toBeInTheDocument();
    expect(line("Voisins").getByText("enregistré")).toBeInTheDocument();
    expect(line("Voisins").getByRole("button", { name: "Supprimer Voisins" })).toBeInTheDocument();
    expect(screen.queryByText("Le babyphone est sur le câble.")).not.toBeInTheDocument();
  });

  it("warns on the line of a network in use in 2.4 GHz", async () => {
    // GIVEN
    babyphone();

    // WHEN
    await renderSection({ link: "wifi", ssid: "Maison", band: "2.4" });

    // THEN
    expect(line("Maison").getByText("connecté · 2,4 GHz · l'image peut se figer")).toBeInTheDocument();
  });

  it("does not warn about the 2.4 GHz of a Wi-Fi when the link is the cable", async () => {
    // GIVEN a babyphone on the cable, its Wi-Fi also joined in 2.4 GHz
    babyphone();

    // WHEN
    await renderSection({ link: "ethernet", ssid: "Maison", band: "2.4" });

    // THEN
    expect(line("Maison").getByText("connecté · 2,4 GHz")).toBeInTheDocument();
    expect(screen.queryByText(/l'image peut se figer/)).not.toBeInTheDocument();
  });

  it("says that the babyphone is on the cable", async () => {
    // GIVEN
    babyphone({ saved: [] });

    // WHEN
    await renderSection({ link: "ethernet" });

    // THEN
    expect(screen.getByText("Le babyphone est sur le câble.")).toBeInTheDocument();
    expect(screen.getByText("Aucun Wi-Fi enregistré.")).toBeInTheDocument();
  });

  it("removes a network after a confirmation that names it, then reads the list again", async () => {
    // GIVEN
    const server = babyphone();
    await renderSection();

    // WHEN the parent asks, then gives up
    await press("Supprimer Voisins");
    expect(screen.getByRole("dialog", { name: "Supprimer « Voisins » ?" })).toBeInTheDocument();
    await press("Annuler");
    expect(server.requests).toEqual([]);

    // WHEN the parent confirms
    await press("Supprimer Voisins");
    await press("Supprimer");

    // THEN
    expect(server.requests).toEqual(["remove other"]);
    expect(screen.queryByText("Voisins")).not.toBeInTheDocument();
  });

  it("says why a removal was refused", async () => {
    // GIVEN a babyphone that joined this network meanwhile
    babyphone(
      {},
      { "POST /api/networks/other/remove": { status: 409, body: { code: "network_in_use", detail: "x" } } },
    );
    await renderSection();

    // WHEN
    await press("Supprimer Voisins");
    await press("Supprimer");

    // THEN
    expect(screen.getByRole("alert")).toHaveTextContent("Le babyphone utilise ce réseau : il le garde.");
  });

  it("saves a network outside the setup Wi-Fi, closes the dialog and reads the list again", async () => {
    // GIVEN
    const server = babyphone();
    const queryClient = await renderSection();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");

    // WHEN
    await addLivebox("Enregistrer");

    // THEN the password left as typed, and nothing of it stays in a cache
    expect(server.requests).toEqual([`add ${JSON.stringify({ ssid: "Livebox-1234", password: " secret #1 " })}`]);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Enregistré. Un mot de passe faux ne se verra que sur place.");
    expect(invalidate).toHaveBeenCalled();
    expect(queryClient.getMutationCache().getAll()).toEqual([]);
    expect(
      JSON.stringify(
        queryClient
          .getQueryCache()
          .getAll()
          .map((q) => [q.queryKey, q.state.data]),
      ),
    ).not.toContain("secret");
  });

  it("says that the babyphone joins on the setup Wi-Fi, then why it could not", async () => {
    // GIVEN the setup Wi-Fi open, and a failure of an earlier choice that is not told at the opening
    const server = babyphone({ setup_open: true, last_failure: { ssid: "Livebox-1234", reason: "wrong_password" } });
    await renderSection({ link: "setup" });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    // WHEN
    server.networks = { ...server.networks, joining: "Livebox-1234", last_failure: null };
    await addLivebox("Rejoindre");

    // THEN
    expect(screen.getByRole("status")).toHaveTextContent(joiningText("Livebox-1234"));

    // WHEN the Wi-Fi of the babyphone comes back with a failure
    server.networks = {
      ...server.networks,
      joining: null,
      last_failure: { ssid: "Livebox-1234", reason: "wrong_password" },
    };
    await elapse(PAGE_POLL_MS);

    // THEN
    expect(screen.getByRole("alert")).toHaveTextContent(
      joinFailureText({ ssid: "Livebox-1234", reason: "wrong_password" }),
    );
    expect(screen.queryByText(joiningText("Livebox-1234"))).not.toBeInTheDocument();
    // AND its password is asked again
    await press("Ajouter un réseau");
    expect(screen.getByLabelText("Mot de passe")).toBeInTheDocument();
  });

  it("stops saying that the babyphone joins once it is on the network", async () => {
    // GIVEN
    const server = babyphone({ setup_open: true, saved: [] });
    await renderSection({ link: "setup" });
    server.networks = { ...server.networks, joining: "Livebox-1234" };
    await addLivebox("Rejoindre");

    // WHEN
    server.networks = {
      ...server.networks,
      setup_open: false,
      joining: null,
      saved: [{ id: "l", ssid: "Livebox-1234", in_use: true }],
    };
    await elapse(PAGE_POLL_MS);

    // THEN
    expect(screen.queryByText(joiningText("Livebox-1234"))).not.toBeInTheDocument();
  });

  /** A join of « Livebox-1234 » from the setup Wi-Fi: gives what moves the babyphone on, and counts its readings. */
  async function joinLivebox() {
    let reads = 0;
    const server = babyphone(
      { setup_open: true, saved: [] },
      {
        "GET /api/networks": () => {
          reads += 1;
          return Response.json(server.networks);
        },
      },
    );
    const queryClient = await renderSection({ link: "setup" });
    server.networks = { ...server.networks, joining: "Livebox-1234" };
    await addLivebox("Rejoindre");

    /** The babyphone answers this from now on, and is seen by the next reading. */
    const moveOn = async (changes: Partial<NetworksOut>, network: Partial<StateOut["network"]>) => {
      server.networks = { ...server.networks, setup_open: false, joining: null, ...changes };
      act(() => {
        queryClient.setQueryData(getStateQueryKey(), makeState({ network }));
      });
      await elapse(PAGE_POLL_MS);
    };
    /** Whether the list is still read every `PAGE_POLL_MS`. */
    const polls = async () => {
      const before = reads;
      await elapse(PAGE_POLL_MS * 3);
      return reads > before;
    };
    return { moveOn, polls };
  }

  const JOINING = joiningText("Livebox-1234");
  const LIVEBOX = (in_use: boolean) => [{ id: "l", ssid: "Livebox-1234", in_use }];
  const NO_INTERNET = { ssid: "Livebox-1234", reason: "no_internet" } as const;

  it("records a success: a later change of network brings no text back", async () => {
    // GIVEN a join that succeeded
    const { moveOn, polls } = await joinLivebox();
    await moveOn({ saved: LIVEBOX(true) }, { link: "wifi", ssid: "Livebox-1234", band: "5" });
    expect(screen.queryByText(JOINING)).not.toBeInTheDocument();
    expect(await polls()).toBe(false);

    // WHEN the babyphone leaves that Wi-Fi
    await moveOn({ saved: LIVEBOX(false) }, { link: "wifi", ssid: "Maison", band: "5" });

    // THEN
    expect(screen.queryByText(JOINING)).not.toBeInTheDocument();
  });

  it("stops reading after a success while the cable stays the link", async () => {
    // GIVEN
    const { moveOn, polls } = await joinLivebox();

    // WHEN the network is in use, and still is once the internet test is surely over
    await moveOn({ saved: LIVEBOX(true) }, { link: "ethernet", ssid: "Livebox-1234", band: "5" });
    await elapse(PAGE_POLL_MS);
    await elapse(PAGE_POLL_MS);

    // THEN
    expect(screen.queryByText(JOINING)).not.toBeInTheDocument();
    expect(await polls()).toBe(false);
  });

  it("freezes a failure: it stays once the babyphone has forgotten it", async () => {
    // GIVEN a join that failed
    const { moveOn, polls } = await joinLivebox();
    await moveOn({ setup_open: true, last_failure: NO_INTERNET }, { link: "setup" });
    expect(await polls()).toBe(false);

    // WHEN the babyphone clears it, and the list is read again
    await moveOn({ setup_open: true, last_failure: null }, { link: "wifi", ssid: "Maison", band: "5" });

    // THEN
    expect(screen.getByRole("alert")).toHaveTextContent(joinFailureText(NO_INTERNET));
    expect(screen.queryByText(JOINING)).not.toBeInTheDocument();
  });

  it.each([
    ["another known network", { link: "wifi", ssid: "Maison", band: "5" }, false],
    ["the cable", { link: "ethernet" }, false],
    ["the setup Wi-Fi", { link: "setup" }, true],
  ] as const)("ends without a failure nor the network in use: %s", async (_case, network, setup_open) => {
    // GIVEN
    const { moveOn, polls } = await joinLivebox();

    // WHEN
    await moveOn({ setup_open, saved: LIVEBOX(false) }, network);
    await elapse(PAGE_POLL_MS);
    await elapse(PAGE_POLL_MS);

    // THEN the text goes, and nothing is read any more
    expect(screen.queryByText(JOINING)).not.toBeInTheDocument();
    expect(await polls()).toBe(false);
  });

  it.each([true, false])(
    "does not conclude while the internet is being tested (in use: %s), then says it has none",
    async (inUse) => {
      // GIVEN a reading with no attempt, no failure and no setup Wi-Fi, the cable being there
      const { moveOn, polls } = await joinLivebox();
      await moveOn({ saved: LIVEBOX(inUse) }, { link: "ethernet", ssid: "Livebox-1234", band: "5" });
      expect(screen.queryByText(JOINING) === null).toBe(inUse);

      // WHEN
      await moveOn({ setup_open: true, last_failure: NO_INTERNET }, { link: "setup" });

      // THEN
      expect(screen.getByRole("alert")).toHaveTextContent(joinFailureText(NO_INTERNET));
      expect(await polls()).toBe(false);
    },
  );

  it("keeps what became of the last choice while the next one is being made", async () => {
    // GIVEN
    babyphone();
    await renderSection();
    await addLivebox("Enregistrer");

    // WHEN the parent opens the dialog, then gives up
    await press("Ajouter un réseau");
    await press("Fermer");

    // THEN
    expect(screen.getByRole("status")).toHaveTextContent("Enregistré.");
  });

  it("gives the focus to the title once a network is removed", async () => {
    // GIVEN
    babyphone();
    await renderSection();

    // WHEN
    await press("Supprimer Voisins");
    await press("Supprimer");

    // THEN
    expect(screen.getByRole("heading", { name: "Réseaux du babyphone" })).toHaveFocus();
  });

  it("reads the list again when the babyphone changes network", async () => {
    // GIVEN
    const server = babyphone();
    const queryClient = await renderSection();

    // WHEN
    server.networks = { ...server.networks, saved: [OTHER] };
    act(() => {
      queryClient.setQueryData(
        getStateQueryKey(),
        makeState({ network: { link: "wifi", ssid: "Voisins", band: "5" } }),
      );
    });
    await elapse(10);

    // THEN
    expect(screen.queryByText("Maison")).not.toBeInTheDocument();
  });

  it("says that the list could not be read, and tries again", async () => {
    // GIVEN a babyphone that fails once
    let calls = 0;
    babyphone(
      {},
      {
        "GET /api/networks": () =>
          ++calls === 1
            ? Promise.reject(new TypeError("down"))
            : Response.json({ saved: [HOME], setup_open: false, joining: null, last_failure: null }),
      },
    );
    await renderSection();
    expect(screen.getByRole("alert")).toHaveTextContent("Le babyphone ne répond pas.");

    // WHEN
    await press("Réessayer");

    // THEN
    expect(screen.getByText("Maison")).toBeInTheDocument();
  });
});
