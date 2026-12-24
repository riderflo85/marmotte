import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { getNestQueryKey } from "../../api/generated/@tanstack/react-query.gen";
import { PAIRING_TIMEOUT_MS } from "../../api/client.ts";
import { type FakeRoute } from "../../test/fakeApi.ts";
import { fakePairingApi } from "../../test/fakePairing.ts";
import { makeNest } from "../../test/stateFixture.ts";
import { NestSettings } from "./NestSettings.tsx";

/** The section as the super admin sees it; `sent` lists the bodies of the `PATCH`. */
function renderNest(answer: FakeRoute = { body: makeNest() }, admin = true) {
  const sent: unknown[] = [];
  const reads = vi.fn();
  fakePairingApi({
    "GET /api/nest": () => {
      reads();
      return Response.json(makeNest({ is_admin: admin }));
    },
    "PATCH /api/nest": async (request) => {
      sent.push(await request.json());
      if (typeof answer === "function") {
        return answer(request);
      }
      return Response.json(answer.body, { status: answer.status ?? 200 });
    },
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  queryClient.setQueryData(getNestQueryKey(), makeNest({ is_admin: admin }));
  render(
    <QueryClientProvider client={queryClient}>
      <NestSettings />
    </QueryClientProvider>,
  );
  return { sent, reads };
}

function type(label: string, value: string): void {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

async function tap(name: string): Promise<void> {
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name }));
    await vi.advanceTimersByTimeAsync(50);
  });
}

const CHANGE = "Changer le code";

function typeCodes(current: string, next: string, again: string): void {
  type("Code de sécurité actuel", current);
  type("Nouveau code de sécurité", next);
  type("Nouveau code, encore une fois", again);
}

afterEach(() => {
  vi.useRealTimers();
});

describe("NestSettings", () => {
  it("shows nothing to a member", () => {
    renderNest(undefined, false);
    expect(screen.queryByRole("heading")).not.toBeInTheDocument();
  });

  it("renames the nest", async () => {
    vi.useFakeTimers();
    const { sent } = renderNest();
    expect(screen.getByLabelText("Nom du nid")).toHaveValue("Test burrow");

    type("Nom du nid", " Other burrow ");
    await tap("Enregistrer le nom du nid");

    expect(sent).toEqual([{ name: "Other burrow" }]);
    expect(screen.getByRole("status")).toHaveTextContent("Nom du nid enregistré.");
  });

  it("changes the security code with the current one, as typed", async () => {
    vi.useFakeTimers();
    const { sent } = renderNest();

    typeCodes("old secret ", " new secret", " new secret");
    await tap(CHANGE);

    expect(sent).toEqual([{ current_security_code: "old secret ", security_code: " new secret" }]);
    expect(screen.getByRole("status")).toHaveTextContent("Code de sécurité changé.");
    expect(screen.getByLabelText("Code de sécurité actuel")).toHaveValue("");
  });

  it("does not send two different new codes", async () => {
    vi.useFakeTimers();
    const { sent } = renderNest();

    typeCodes("old secret", "new secret", "new secreT");
    await tap(CHANGE);

    expect(sent).toEqual([]);
    expect(screen.getByRole("alert")).toHaveTextContent("Les deux codes de sécurité ne sont pas pareils.");
  });

  it("keeps what was typed after a refusal, and counts down after too many tries", async () => {
    vi.useFakeTimers();
    renderNest({ status: 429, body: { code: "too_many_attempts", detail: "x", retry_after_s: 5 } });

    typeCodes("old secret", "new secret", "new secret");
    await tap(CHANGE);

    expect(screen.getByRole("alert")).toHaveTextContent("Trop d'essais.");
    expect(screen.getByText("Nouvel essai possible dans 5 s.")).toBeInTheDocument();
    expect(screen.getByLabelText("Nouveau code de sécurité")).toHaveValue("new secret");
    expect(screen.getByRole("button", { name: CHANGE })).toBeDisabled();
  });

  it("says after a silence that the code may have changed", async () => {
    vi.useFakeTimers();
    renderNest(() => Promise.reject(new TypeError("down")));

    typeCodes("old secret", "new secret", "new secret");
    await tap(CHANGE);

    expect(screen.getByRole("alert")).toHaveTextContent("Le code a peut-être changé quand même");
  });

  it("waits longer than an ordinary request to change the code", async () => {
    vi.useFakeTimers();
    renderNest();
    const timeout = vi.spyOn(AbortSignal, "timeout");

    typeCodes("old secret", "new secret", "new secret");
    await tap(CHANGE);

    expect(timeout).toHaveBeenCalledWith(PAIRING_TIMEOUT_MS);
    timeout.mockRestore();
  });

  it.each([
    ["the name", () => type("Nom du nid", "Other burrow"), "Enregistrer le nom du nid"],
    ["the code", () => typeCodes("old secret", "new secret", "new secret"), CHANGE],
  ])("reads the nest again after a change of %s", async (_case, fill, button) => {
    vi.useFakeTimers();
    const { reads } = renderNest();
    await act(() => vi.advanceTimersByTimeAsync(50));
    const before = reads.mock.calls.length;

    fill();
    await tap(button);

    expect(reads.mock.calls.length).toBe(before + 1);
  });
});
