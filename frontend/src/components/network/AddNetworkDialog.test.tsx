import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { getNearbyNetworksQueryKey, getNetworksQueryKey } from "../../api/generated/@tanstack/react-query.gen";
import { SCAN_POLL_MS } from "../../network/poll.ts";
import { type FakeRoute, useFakeApi as fakeApiRoutes } from "../../test/fakeApi.ts";
import { makeNearby } from "../../test/nearbyFixture.ts";
import { AddNetworkDialog } from "./AddNetworkDialog.tsx";

/** Twice: what React renders at the end of the first `act` (a reading just enabled) starts in the second. */
async function elapse(ms = 10) {
  for (const step of [ms, 10]) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(step);
    });
  }
}

/** The dialog on a babyphone whose search ends at the second reading; `asked` lists its requests in order. */
async function renderDialog(routes: Record<string, FakeRoute> = {}, saveOnly = true) {
  const asked: string[] = [];
  let reads = 0;
  fakeApiRoutes({
    "POST /api/networks/scan": () => {
      asked.push("scan");
      return new Response(null, { status: 202 });
    },
    "GET /api/networks/nearby": () => {
      asked.push("nearby");
      reads += 1;
      return Response.json({ networks: [makeNearby()], scanning: reads < 2 });
    },
    ...routes,
  });
  const onChosen = vi.fn(() => Promise.resolve());
  const onClose = vi.fn();
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const invalidate = vi.spyOn(queryClient, "invalidateQueries");
  render(
    <QueryClientProvider client={queryClient}>
      <AddNetworkDialog saveOnly={saveOnly} onChosen={onChosen} onClose={onClose} />
    </QueryClientProvider>,
  );
  await elapse();
  return { asked, onChosen, onClose, invalidate };
}

async function press(name: string | RegExp) {
  fireEvent.click(screen.getByRole("button", { name }));
  await elapse();
}

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("AddNetworkDialog", () => {
  it("searches, then reads the list again while the search runs", async () => {
    // GIVEN / WHEN
    const { asked } = await renderDialog();

    // THEN the search is asked before the list is read
    expect(screen.getByRole("dialog", { name: "Ajouter un réseau" })).toBeInTheDocument();
    expect(asked).toEqual(["scan", "nearby"]);
    expect(screen.getByText("Recherche des réseaux…")).toBeInTheDocument();

    // WHEN
    await elapse(SCAN_POLL_MS);

    // THEN the search is over, and nothing is read any more
    expect(screen.queryByText("Recherche des réseaux…")).not.toBeInTheDocument();
    await elapse(SCAN_POLL_MS * 3);
    expect(asked).toEqual(["scan", "nearby", "nearby"]);

    // WHEN
    await press("Relancer la recherche");

    // THEN
    expect(asked.slice(3)).toEqual(["scan", "nearby"]);
  });

  it("searches only when asked on the setup Wi-Fi, which a search would cut", async () => {
    // GIVEN / WHEN
    const { asked } = await renderDialog({}, false);

    // THEN the last list is shown, and nothing was searched
    expect(asked).toEqual(["nearby"]);
    expect(screen.getByRole("button", { name: /^Livebox-1234/ })).toBeInTheDocument();

    // WHEN the fake list stops saying that a search runs, then the parent asks for one
    await elapse(SCAN_POLL_MS);
    await press("Relancer la recherche");

    // THEN
    expect(asked.slice(2)).toEqual(["scan", "nearby"]);
  });

  it("keeps the dialog open and says why a network is not taken", async () => {
    // GIVEN a network that is already saved
    const { onChosen, invalidate } = await renderDialog({
      "POST /api/networks": { status: 409, body: { code: "network_known", detail: "x" } },
    });

    // WHEN
    await press(/^Livebox-1234/);
    fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: "password" } });
    await press("Enregistrer");

    // THEN
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Ce réseau est déjà enregistré : supprime-le pour changer son mot de passe.",
    );
    expect(onChosen).not.toHaveBeenCalled();
    // AND the lists are read again: the save may have been made all the same
    expect(invalidate).toHaveBeenCalledWith({ queryKey: getNetworksQueryKey() });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: getNearbyNetworksQueryKey() });
  });

  it("says that a search was refused", async () => {
    // GIVEN / WHEN
    await renderDialog({
      "POST /api/networks/scan": { status: 409, body: { code: "network_busy", detail: "x" } },
    });

    // THEN
    expect(screen.getByRole("alert")).toHaveTextContent("Le babyphone s'occupe déjà de son réseau");
  });

  it("closes on « Fermer »", async () => {
    // GIVEN
    const { onClose } = await renderDialog();

    // WHEN
    await press("Fermer");

    // THEN
    expect(onClose).toHaveBeenCalled();
  });
});
