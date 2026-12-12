import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { getPreferencesQueryKey, getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { type FakeRoute, useFakeApi } from "../test/fakeApi.ts";
import { makeState } from "../test/stateFixture.ts";
import { DayNightToggle } from "./DayNightToggle.tsx";

/** The preferences the babyphone answers a change with. */
const PREFERENCES = {
  anti_burst_pause_s: 20,
  camera_on_demand: true,
  countdown_s: 30,
  day_night: "night",
  sensitivity: "medium",
  temperature_offset_c: 0,
};

/**
 * Renders the toggle on a cache that holds a state with the given position of the filter. `patch` is what the babyphone
 * answers to a change; the body of each change it receives goes into `bodies`.
 */
function renderToggle(dayNight: "day" | "night", patch: FakeRoute = { body: PREFERENCES }) {
  const bodies: unknown[] = [];
  // eslint-disable-next-line react-hooks/rules-of-hooks -- test helper, not a hook
  useFakeApi({
    "PATCH /api/preferences": async (request) => {
      bodies.push(await request.json());
      if (typeof patch === "function") {
        return patch(request);
      }
      return patch.body === undefined
        ? new Response(null, { status: patch.status ?? 200 })
        : Response.json(patch.body, { status: patch.status ?? 200 });
    },
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const state = makeState({ mode: "sieste", service: "sieste", camera: { day_night: dayNight } });
  queryClient.setQueryData(getStateQueryKey(), state);
  render(
    <QueryClientProvider client={queryClient}>
      <DayNightToggle />
    </QueryClientProvider>,
  );
  return { bodies, queryClient, state };
}

describe("DayNightToggle", () => {
  it.each([
    ["day", "Jour", "Nuit"],
    ["night", "Nuit", "Jour"],
  ] as const)("marks the position of the camera in the state: %s", (dayNight, pressed, other) => {
    // GIVEN a camera in the given position
    renderToggle(dayNight);

    // THEN its button is the pressed one
    expect(screen.getByRole("button", { name: pressed })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: other })).toHaveAttribute("aria-pressed", "false");
  });

  it("asks the babyphone for the other position, and reads the settings again", async () => {
    // GIVEN a camera by day
    const { bodies, queryClient } = renderToggle("day");
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");

    // WHEN the parent chooses the night
    fireEvent.click(screen.getByRole("button", { name: "Nuit" }));

    // THEN the babyphone is asked to change `day_night` only, and the settings are read again
    await waitFor(() => expect(bodies).toEqual([{ day_night: "night" }]));
    await waitFor(() => expect(invalidate).toHaveBeenCalledTimes(1));
    expect(invalidate).toHaveBeenCalledWith({ queryKey: getPreferencesQueryKey() });
  });

  it("does not write the state: the new position comes with the stream", async () => {
    // GIVEN a camera by day, and the state of the babyphone as the stream wrote it
    const { bodies, queryClient, state } = renderToggle("day");

    // WHEN the parent chooses the night, and the babyphone accepts
    fireEvent.click(screen.getByRole("button", { name: "Nuit" }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    await waitFor(() => expect(screen.getByRole("button", { name: "Nuit" })).toBeEnabled());

    // THEN the state in the cache is still the one of the stream (the alarm reads it as the state of the last contact),
    // and the toggle still shows the position of the camera
    expect(queryClient.getQueryData(getStateQueryKey())).toBe(state);
    expect(screen.getByRole("button", { name: "Jour" })).toHaveAttribute("aria-pressed", "true");
  });

  it("sends nothing when the parent chooses the position the camera already has", async () => {
    // GIVEN a camera by day
    const { bodies } = renderToggle("day");

    // WHEN the parent presses "Jour", and the requests that would have gone out have had their turn
    fireEvent.click(screen.getByRole("button", { name: "Jour" }));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    // THEN nothing is sent
    expect(bodies).toEqual([]);
  });

  it("shows the refusal of the babyphone", async () => {
    // GIVEN a babyphone that refuses the change (maintenance)
    renderToggle("day", { status: 503, body: { detail: "Maintenance.", code: "maintenance" } });

    // WHEN the parent chooses the night
    fireEvent.click(screen.getByRole("button", { name: "Nuit" }));

    // THEN the text of that refusal is shown
    expect(await screen.findByRole("alert")).toHaveTextContent("Le babyphone est en maintenance.");
  });

  it("says so when the babyphone cannot be reached", async () => {
    // GIVEN a babyphone that does not answer
    renderToggle("day", () => {
      throw new TypeError("Failed to fetch");
    });

    // WHEN the parent chooses the night
    fireEvent.click(screen.getByRole("button", { name: "Nuit" }));

    // THEN a message says the change was not made
    expect(await screen.findByRole("alert")).toHaveTextContent("Le babyphone ne répond pas");
  });

  it("forgets the message when the next try goes through", async () => {
    // GIVEN a first change that is refused, then one that is accepted
    let tries = 0;
    renderToggle("day", () =>
      ++tries === 1
        ? Response.json({ detail: "Maintenance.", code: "maintenance" }, { status: 503 })
        : Response.json(PREFERENCES),
    );
    fireEvent.click(screen.getByRole("button", { name: "Nuit" }));
    await screen.findByRole("alert");

    // WHEN the parent tries again
    fireEvent.click(screen.getByRole("button", { name: "Nuit" }));

    // THEN the old message goes
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
  });
});
