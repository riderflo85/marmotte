import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { DURABLE_CUT_MS, type LiveTrouble } from "../connection/diagnosis.ts";
import { useFakeApi } from "../test/fakeApi.ts";
import { makeState } from "../test/stateFixture.ts";
import { ProblemBanner } from "./ProblemBanner.tsx";

const NOW = new Date("2026-12-09T10:00:00Z");

/** Renders the banner on a cache that holds a state (the babyphone answers), or none and a read that fails. */
function renderBanner(props: { liveTrouble: LiveTrouble; troubleSince: number | null }, state?: "none"): void {
  // eslint-disable-next-line react-hooks/rules-of-hooks -- test helper, not a hook
  useFakeApi(state === "none" ? { "GET /api/state": { status: 500 } } : {});
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  if (state !== "none") {
    queryClient.setQueryData(getStateQueryKey(), makeState({ mode: "sieste", service: "sieste" }));
  }
  render(
    <QueryClientProvider client={queryClient}>
      <ProblemBanner {...props} />
    </QueryClientProvider>,
  );
}

/** Makes `navigator.onLine` say what the test wants. */
function setOnLine(value: boolean): void {
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(value);
}

describe("ProblemBanner", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(NOW);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("shows nothing when nothing is wrong", () => {
    // GIVEN a live with no trouble, a device on the network and a babyphone that answers
    renderBanner({ liveTrouble: "none", troubleSince: null });

    // THEN there is no banner
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("says the live is broken on the babyphone", () => {
    // GIVEN a live that does not come, the babyphone answering
    renderBanner({ liveTrouble: "broken", troubleSince: NOW.getTime() });

    // THEN the banner says so, and that the alerts go on
    expect(screen.getByRole("status")).toHaveTextContent("Le live est en panne sur le babyphone, nouvel essai…");
    expect(screen.getByRole("status")).toHaveTextContent("Les alertes continuent.");
  });

  it("says the image is frozen", () => {
    // GIVEN an image that stopped
    renderBanner({ liveTrouble: "frozen", troubleSince: NOW.getTime() });

    // THEN the banner says so
    expect(screen.getByRole("status")).toHaveTextContent("Image figée, reconnexion…");
  });

  it("puts the device before the live: no network", () => {
    // GIVEN a device without a network and a live that does not come
    setOnLine(false);
    renderBanner({ liveTrouble: "broken", troubleSince: NOW.getTime() });

    // THEN the banner names the device, not the live
    expect(screen.getByRole("status")).toHaveTextContent("Cet appareil n'a plus de réseau.");
    expect(screen.queryByText(/Le live est en panne/)).not.toBeInTheDocument();
  });

  it("puts the babyphone before the live: it was never reached and its state cannot be read", async () => {
    // GIVEN a babyphone that never answered since the app opened, and a live that does not come
    renderBanner({ liveTrouble: "broken", troubleSince: NOW.getTime() }, "none");

    // THEN, once the read of the state has failed, the banner names the babyphone
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(screen.getByRole("status")).toHaveTextContent("Le babyphone ne répond pas.");
  });

  it("warns strongly when the live has not come back for 2 min", () => {
    // GIVEN a live that does not come, since just under 2 min
    renderBanner({ liveTrouble: "broken", troubleSince: NOW.getTime() - DURABLE_CUT_MS + 1_000 });
    expect(screen.getByRole("status")).toHaveTextContent("Le live est en panne");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    // WHEN 2 min have gone by
    act(() => {
      vi.advanceTimersByTime(1_000);
    });

    // THEN the warning is strong, and says the alerts go on
    expect(screen.getByRole("alert")).toHaveTextContent("Le live ne revient pas.");
    expect(screen.getByRole("alert")).toHaveTextContent("Les alertes continuent.");
    expect(screen.queryByText(/nouvel essai/)).not.toBeInTheDocument();
  });

  it("warns strongly for an image that stays frozen", () => {
    // GIVEN an image frozen for 2 min
    renderBanner({ liveTrouble: "frozen", troubleSince: NOW.getTime() - DURABLE_CUT_MS });

    // THEN the warning is the strong one
    expect(screen.getByRole("alert")).toHaveTextContent("Le live ne revient pas.");
  });

  it("keeps the cause of the device when the cut is long: the live is not what is cut", () => {
    // GIVEN a device without a network, and a live lost for more than 2 min
    setOnLine(false);
    renderBanner({ liveTrouble: "broken", troubleSince: NOW.getTime() - 2 * DURABLE_CUT_MS });

    // THEN the banner still says the device has no network (the live is not the cause)
    expect(screen.getByRole("status")).toHaveTextContent("Cet appareil n'a plus de réseau.");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
