import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { SetupWifiOut } from "../api/generated";
import { PAGE_POLL_MS, SCAN_POLL_MS } from "../network/poll.ts";
import { joiningText } from "../network/joinTexts.ts";
import { type FakeRoute, useFakeApi as fakeBabyphone } from "../test/fakeApi.ts";
import { makeNearby } from "../test/nearbyFixture.ts";
import { SetupPage } from "./SetupPage.tsx";

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

const PASSWORD = "secret-of-the-box";

function page(changes: Partial<SetupWifiOut> = {}): SetupWifiOut {
  return {
    networks: [makeNearby({ ssid: "Maison", saved: true }), makeNearby()],
    scanning: false,
    joining: null,
    last_failure: null,
    app_url: "https://marmotte.example",
    certificate_ends_at: null,
    ...changes,
  };
}

function refused(status: number, code: string): () => Response {
  return () => Response.json({ detail: `Refused: ${code}.`, code }, { status });
}

/** Lets `ms` of the fake clock go by, with the requests and the renders that wait. */
async function elapse(ms = 0): Promise<void> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
    // A reading that starts as the time runs out: its answer, then what TanStack Query schedules to tell of it.
    await vi.advanceTimersByTimeAsync(1);
    await vi.advanceTimersByTimeAsync(1);
  });
}

/**
 * Renders the page over a babyphone that the test drives: `answer` is what the next reading gets (`"cut"`: nothing),
 * `join` what a choice gets. `readings` counts the readings, `posted` lists the writes with their body.
 */
async function renderPage(first: SetupWifiOut | "cut" = page(), routes: Record<string, FakeRoute> = {}) {
  const babyphone = {
    answer: first as SetupWifiOut | "cut" | (() => Response | Promise<Response>),
    readings: 0,
    posted: [] as { path: string; body: unknown }[],
  };
  const write = (status: number, body?: unknown) => async (request: Request) => {
    const text = await request.text();
    babyphone.posted.push({ path: new URL(request.url).pathname, body: text ? JSON.parse(text) : undefined });
    return body === undefined ? new Response(null, { status }) : Response.json(body, { status });
  };
  fakeBabyphone({
    "GET /api/setup-wifi": () => {
      babyphone.readings += 1;
      if (babyphone.answer === "cut") {
        return Promise.reject(new TypeError("cut"));
      }
      return typeof babyphone.answer === "function" ? babyphone.answer() : Response.json(babyphone.answer);
    },
    "POST /api/setup-wifi/join": write(202, { joining: true }),
    "POST /api/setup-wifi/scan": write(202),
    "POST /api/setup-wifi/touch": write(204),
    ...routes,
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, networkMode: "always" } } });
  render(
    <QueryClientProvider client={queryClient}>
      <SetupPage />
    </QueryClientProvider>,
  );
  await elapse();
  return { babyphone, queryClient };
}

async function choose(ssid: string, password?: string): Promise<void> {
  fireEvent.click(screen.getByRole("button", { name: new RegExp(`^${ssid}`) }));
  if (password !== undefined) {
    fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: password } });
    fireEvent.click(screen.getByRole("button", { name: "Rejoindre" }));
  }
  await elapse();
}

describe("SetupPage", () => {
  it("shows the title, the networks and the address of the app", async () => {
    await renderPage();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Choisis le Wi-Fi du lieu");
    expect(screen.getByRole("button", { name: /^Livebox-1234/ })).toBeInTheDocument();
    expect(screen.getByText("https://marmotte.example")).toBeInTheDocument();
    expect(screen.getByText(/Safari ou Chrome/)).toBeInTheDocument();
  });

  it("waits and asks again while the babyphone does not answer", async () => {
    const { babyphone } = await renderPage("cut");
    expect(screen.getByRole("status")).toHaveTextContent("En attente du babyphone…");
    babyphone.answer = refused(403, "setup_wifi_closed");
    await elapse(PAGE_POLL_MS);
    expect(screen.getByRole("status")).toHaveTextContent("En attente du babyphone…");
    babyphone.answer = page();
    await elapse(PAGE_POLL_MS);
    expect(screen.getByRole("button", { name: /^Maison/ })).toBeInTheDocument();
  });

  it("reads again every 5 s, more often during a search, and keeps the list when a reading fails", async () => {
    const { babyphone } = await renderPage();
    expect(babyphone.readings).toBe(1);
    await elapse(PAGE_POLL_MS - 100);
    expect(babyphone.readings).toBe(1);
    babyphone.answer = page({ scanning: true });
    await elapse(100);
    expect(babyphone.readings).toBe(2);
    expect(screen.getByRole("status")).toHaveTextContent("Recherche des réseaux…");
    babyphone.answer = "cut";
    await elapse(SCAN_POLL_MS);
    expect(babyphone.readings).toBe(3);
    expect(screen.getByRole("button", { name: /^Maison/ })).toBeInTheDocument();
  });

  it("asks for a search with ↻ and reads at once", async () => {
    const { babyphone } = await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Relancer la recherche" }));
    await elapse();
    expect(babyphone.posted.map((write) => write.path)).toContain("/api/setup-wifi/scan");
    expect(babyphone.readings).toBe(2);
  });

  it("keeps the departure message, whatever the babyphone says until it gives a failure", async () => {
    const { babyphone } = await renderPage();
    await choose("Maison");
    expect(babyphone.posted.at(-1)).toEqual({ path: "/api/setup-wifi/join", body: { ssid: "Maison" } });
    const message = () => screen.getByRole("status");
    expect(message()).toHaveTextContent(joiningText("Maison"));
    for (const answer of ["cut", refused(403, "setup_wifi_closed"), page({ joining: "Maison" }), page()] as const) {
      babyphone.answer = answer;
      await elapse(PAGE_POLL_MS);
      expect(message()).toHaveTextContent(joiningText("Maison"));
    }
    expect(screen.getByText("https://marmotte.example")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Livebox-1234/ })).not.toBeInTheDocument();
  });

  it("shows the failure and the list again, and asks a refused password again", async () => {
    const { babyphone } = await renderPage();
    await choose("Livebox-1234", PASSWORD);
    babyphone.answer = page({ last_failure: { ssid: "Livebox-1234", reason: "wrong_password" } });
    await elapse(PAGE_POLL_MS);
    expect(screen.getByRole("alert")).toHaveTextContent("Mot de passe refusé pour « Livebox-1234 ».");
    expect(screen.queryByText(joiningText("Livebox-1234"))).not.toBeInTheDocument();
    expect(screen.getByLabelText("Mot de passe")).toHaveValue("");
    expect(screen.getByLabelText("Mot de passe")).toHaveFocus();
  });

  it("does not take the failure of the previous choice for the failure of this one", async () => {
    const failed = page({ last_failure: { ssid: "Maison", reason: "not_found" } });
    await renderPage(failed);
    await choose("Maison");
    expect(screen.getByRole("status")).toHaveTextContent(joiningText("Maison"));
  });

  it("says the departure of a network that another page chose", async () => {
    await renderPage(page({ joining: "Maison" }));
    expect(screen.getByRole("status")).toHaveTextContent(joiningText("Maison"));
  });

  it("says a refusal of the request and keeps the list", async () => {
    await renderPage(page(), { "POST /api/setup-wifi/join": refused(409, "network_busy") });
    await choose("Maison");
    expect(screen.getByRole("alert")).toHaveTextContent("Le babyphone s'occupe déjà de son réseau");
    expect(screen.getByRole("button", { name: /^Maison/ })).toBeEnabled();
  });

  it("never keeps the password in the cache of the queries nor of the mutations", async () => {
    const { babyphone, queryClient } = await renderPage();
    await choose("Livebox-1234", PASSWORD);
    expect(babyphone.posted.at(-1)?.body).toEqual({ ssid: "Livebox-1234", password: PASSWORD });
    const cached = JSON.stringify([
      queryClient
        .getQueryCache()
        .getAll()
        .map((query) => [query.queryKey, query.state]),
      queryClient
        .getMutationCache()
        .getAll()
        .map((mutation) => mutation.state),
    ]);
    expect(cached).not.toContain(PASSWORD);
  });

  it.each([
    ["2000-01-01T00:00:00Z", true],
    ["2999-01-01T00:00:00Z", false],
  ])("judges a certificate that ends at %s by the clock of the phone", async (end, expired) => {
    await renderPage(page({ certificate_ends_at: end }));
    await choose("Maison");
    expect(screen.queryByText(/quelques minutes de plus/) !== null).toBe(expired);
  });

  it("reports the touches of the parent, not the opening of the page", async () => {
    const { babyphone } = await renderPage();
    await elapse(PAGE_POLL_MS);
    expect(babyphone.posted).toEqual([]);
    fireEvent.pointerDown(window);
    await elapse();
    expect(babyphone.posted.map((write) => write.path)).toEqual(["/api/setup-wifi/touch"]);
  });

  it("offers the list again once a reading made after the choice says that nothing is being joined", async () => {
    const { babyphone } = await renderPage();
    await choose("Maison");
    const again = () => screen.queryByRole("button", { name: "Choisir un autre réseau" });
    for (const answer of ["cut", page({ joining: "Maison" })] as const) {
      expect(again()).not.toBeInTheDocument();
      babyphone.answer = answer;
      await elapse(PAGE_POLL_MS);
    }
    expect(again()).not.toBeInTheDocument();
    babyphone.answer = page();
    await elapse(PAGE_POLL_MS);
    expect(screen.getByRole("status")).toHaveTextContent(joiningText("Maison"));
    fireEvent.click(again()!);
    expect(screen.getByRole("button", { name: /^Livebox-1234/ })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
  });

  it("says that the choice is being sent until the babyphone answers", async () => {
    let answer: (response: Response) => void = () => {};
    await renderPage(page(), {
      "POST /api/setup-wifi/join": () => new Promise<Response>((resolve) => (answer = resolve)),
    });
    await choose("Maison");
    expect(screen.getByRole("status")).toHaveTextContent("Envoi au babyphone…");
    answer(Response.json({ joining: true }, { status: 202 }));
    await elapse();
    expect(screen.queryByText("Envoi au babyphone…")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(joiningText("Maison"));
  });

  const lost = { "POST /api/setup-wifi/join": () => Promise.reject(new TypeError("cut")) };
  const refusedPassword = { ssid: "Livebox-1234", reason: "wrong_password" } as const;

  it("lets a later reading take over from a choice whose answer was lost", async () => {
    const { babyphone } = await renderPage(page(), lost);
    await choose("Livebox-1234", PASSWORD);
    expect(screen.getByRole("alert")).toHaveTextContent("Le babyphone ne répond pas.");
    babyphone.answer = page({ joining: "Livebox-1234" });
    await elapse(PAGE_POLL_MS);
    expect(screen.getByRole("status")).toHaveTextContent(joiningText("Livebox-1234"));
    babyphone.answer = page({ last_failure: refusedPassword });
    await elapse(PAGE_POLL_MS);
    expect(screen.queryByText("Le babyphone ne répond pas.")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Mot de passe")).toHaveFocus();
  });

  it.each([
    ["a new failure", page(), []],
    ["the same failure as before, after a cut", page({ last_failure: refusedPassword }), ["cut"]],
  ] as const)("takes over with %s, and asks the refused password again", async (_case, first, between) => {
    const { babyphone } = await renderPage(first, lost);
    // With the same failure as before, the form is already open.
    if (screen.queryByLabelText("Mot de passe") === null) {
      await choose("Livebox-1234", PASSWORD);
    } else {
      fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: PASSWORD } });
      fireEvent.click(screen.getByRole("button", { name: "Rejoindre" }));
      await elapse();
    }
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    for (const answer of [...between, page({ last_failure: refusedPassword })]) {
      babyphone.answer = answer;
      await elapse(PAGE_POLL_MS);
    }
    expect(screen.queryByText("Le babyphone ne répond pas.")).not.toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Mot de passe refusé");
    expect(screen.getByLabelText("Mot de passe")).toHaveValue("");
  });

  it("keeps saying that it got no answer while the readings tell of nothing new", async () => {
    await renderPage(page({ last_failure: { ssid: "Maison", reason: "not_found" } }), lost);
    await choose("Maison");
    await elapse(PAGE_POLL_MS);
    expect(screen.getByText("Le babyphone ne répond pas.")).toBeInTheDocument();
  });

  it("ignores a reading that was in flight when the choice was made", async () => {
    const { babyphone } = await renderPage();
    let answer: (response: Response) => void = () => {};
    babyphone.answer = () => new Promise<Response>((resolve) => (answer = resolve));
    await elapse(PAGE_POLL_MS);
    expect(babyphone.readings).toBe(2);
    await choose("Maison");
    answer(Response.json(page({ last_failure: { ssid: "Maison", reason: "not_found" } })));
    await elapse();
    expect(screen.getByRole("status")).toHaveTextContent(joiningText("Maison"));
  });
});
