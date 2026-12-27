import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { renderAppWithState } from "../../test/renderAppWithState.tsx";
import { makePreferences, makeState } from "../../test/stateFixture.ts";
import { streamBrings, streamIs } from "../../test/stream.ts";

const TEXT = "Le babyphone est sur son propre Wi-Fi : aucune alerte ne peut partir. Choisis un réseau.";
const TOUCH = "POST /api/networks/touch";
const SETUP = makeState({ network: { status: "failed", link: "setup" } });

function renderAt(path: string, state = SETUP) {
  return renderAppWithState(state, {
    path,
    routes: { [TOUCH]: { status: 204 }, "GET /api/preferences": { body: makePreferences() } },
  });
}

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("SetupWifiBanner", () => {
  it.each(["/", "/live", "/phones", "/settings", "/setup?step=mode"])(
    "is on %s, with the way to the networks",
    async (path) => {
      // GIVEN / WHEN the app on the setup Wi-Fi
      await renderAt(path);

      // THEN
      expect(screen.getByRole("link", { name: "Choisir un réseau" })).toHaveAttribute("href", "/settings#networks");
      expect(screen.getAllByText(TEXT).length).toBeGreaterThan(0);
    },
  );

  it("reports a gesture while it is there, and no more once it is gone", async () => {
    // GIVEN
    const { queryClient, requests } = await renderAt("/");
    expect(requests).not.toContain(TOUCH);

    // WHEN
    fireEvent.pointerDown(window);

    // THEN
    await waitFor(() => expect(requests).toContain(TOUCH));

    // WHEN the babyphone joined a network
    await streamBrings(queryClient, makeState());
    requests.length = 0;
    fireEvent.keyDown(window);

    // THEN
    expect(screen.queryByText(TEXT)).not.toBeInTheDocument();
    expect(requests).not.toContain(TOUCH);
  });

  it("sends nothing for a gesture outside the setup Wi-Fi", async () => {
    // GIVEN
    const { requests } = await renderAt("/", makeState());

    // WHEN
    fireEvent.pointerDown(window);

    // THEN
    expect(screen.queryByText(TEXT)).not.toBeInTheDocument();
    expect(requests).not.toContain(TOUCH);
  });

  it("leaves a babyphone that does not answer to the banner of the cut", async () => {
    // GIVEN
    streamIs({ status: "silent", lastMessageAt: 0, reachedSinceOpening: true });

    // WHEN
    await renderAt("/");

    // THEN
    expect(screen.queryByRole("link", { name: "Choisir un réseau" })).not.toBeInTheDocument();
  });
});
