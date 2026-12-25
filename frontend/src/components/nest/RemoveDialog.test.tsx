import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { NestOut, StateOut } from "../../api/generated";
import { PAIRING_TIMEOUT_MS } from "../../api/client.ts";
import { fakePairingApi } from "../../test/fakePairing.ts";
import { type FakeRoute } from "../../test/fakeApi.ts";
import { makeNest, makePhone, makeState } from "../../test/stateFixture.ts";
import { RemoveDialog } from "./RemoveDialog.tsx";

const PEOPLE = [
  { id: 1, name: "Parent A", is_admin: true },
  { id: 2, name: "Parent B", is_admin: false },
];
const ADMIN = makeNest({ people: PEOPLE });
const MEMBER = makeNest({ people: PEOPLE, phone_id: 2, person_id: 2, is_admin: false });
const A = makePhone({ id: 1, name: "iPhone", person_id: 1 });
const A2 = makePhone({ id: 4, name: "PC", person_id: 1 });
const B = makePhone({ id: 2, name: "Tablette", person_id: 2 });
const STATE = makeState({ recipients: [A, A2, B] });
const REMOVE = "POST /api/phones/1/remove";

const CODE = () => screen.queryByLabelText("Code de sécurité");
const confirm = () => screen.getByRole("button", { name: "Retirer" });

function removing(routes: Record<string, FakeRoute> = {}) {
  const sent: unknown[] = [];
  const answered = routes[REMOVE] ?? { status: 204 };
  fakePairingApi({
    ...routes,
    [REMOVE]: async (request) => {
      sent.push(await request.json());
      if (typeof answered === "function") {
        return answered(request);
      }
      return answered.body === undefined
        ? new Response(null, { status: answered.status })
        : Response.json(answered.body, { status: answered.status });
    },
  });
  return sent;
}

function renderDialog(nest: NestOut, deviceId = 1, state: StateOut = STATE) {
  const onClose = vi.fn();
  const dialog = (now: StateOut) => <RemoveDialog nest={nest} deviceId={deviceId} state={now} onClose={onClose} />;
  const view = render(dialog(state));
  return { onClose, brings: (now: StateOut) => view.rerender(dialog(now)) };
}

async function tap(): Promise<void> {
  await act(async () => {
    fireEvent.click(confirm());
    await vi.advanceTimersByTimeAsync(50);
  });
}

function type(code: string): void {
  fireEvent.change(screen.getByLabelText("Code de sécurité"), { target: { value: code } });
}

afterEach(() => {
  vi.useRealTimers();
});

describe("RemoveDialog", () => {
  it("asks a member the security code to remove the device of another person, taken as typed", async () => {
    // GIVEN
    vi.useFakeTimers();
    const sent = removing();
    const { onClose } = renderDialog(MEMBER);
    expect(confirm()).toBeDisabled();

    // WHEN
    type("  code secret ");
    await tap();

    // THEN
    expect(sent).toEqual([{ security_code: "  code secret " }]);
    expect(onClose).toHaveBeenCalledWith({ lastOfPerson: false });
  });

  it("asks the super admin no code", async () => {
    vi.useFakeTimers();
    const sent: unknown[] = [];
    fakePairingApi({
      "POST /api/phones/2/remove": async (request) => {
        sent.push(await request.json());
        return new Response(null, { status: 204 });
      },
    });
    const { onClose } = renderDialog(ADMIN, 2);
    expect(CODE()).not.toBeInTheDocument();

    await tap();

    expect(sent).toEqual([{}]);
    // The last device of Parent B: the super admin is told.
    expect(onClose).toHaveBeenCalledWith({ lastOfPerson: true });
  });

  it("says clearly that this device leaves, without a code", () => {
    removing();
    renderDialog(MEMBER, 2, makeState({ recipients: [A, B] }));

    expect(screen.getByText(/C'est cet appareil/)).toBeInTheDocument();
    expect(CODE()).not.toBeInTheDocument();
  });

  it("does not send a security code shorter than the nest's", () => {
    removing();
    renderDialog(MEMBER);

    type("1234567");
    expect(confirm()).toBeDisabled();

    type("12345678");
    expect(confirm()).toBeEnabled();
  });

  it("removing itself, reads the babyphone before closing: the refusal unpairs at once", async () => {
    // GIVEN this device is the one removed
    vi.useFakeTimers();
    let read = 0;
    const calls: string[] = [];
    fakePairingApi({
      "POST /api/phones/2/remove": { status: 204 },
      "GET /api/state": () => {
        read += 1;
        calls.push("read");
        return Response.json({ code: "not_paired", detail: "x" }, { status: 401 });
      },
    });
    const { onClose } = renderDialog(MEMBER, 2, makeState({ recipients: [A, B] }));
    onClose.mockImplementation(() => calls.push("close"));

    // WHEN
    await tap();

    // THEN
    expect(read).toBe(1);
    expect(calls).toEqual(["read", "close"]);
  });

  it("removing itself, stays busy while it reads the babyphone, even once the state no longer has it", async () => {
    // GIVEN a removal of this device accepted, and a read that does not answer
    vi.useFakeTimers();
    removing({
      "POST /api/phones/2/remove": { status: 204 },
      "GET /api/state": () => new Promise<Response>(() => {}),
    });
    const { onClose, brings } = renderDialog(MEMBER, 2, makeState({ recipients: [A, B] }));

    // WHEN
    await tap();

    // THEN
    expect(screen.getByRole("button", { name: "Annuler" })).toBeDisabled();
    expect(confirm()).toBeDisabled();
    fireEvent(screen.getByRole("dialog"), new Event("cancel", { cancelable: true }));
    expect(onClose).not.toHaveBeenCalled();

    // WHEN the stream brings the state without it
    brings(makeState({ recipients: [A] }));

    // THEN
    expect(screen.queryByRole("button", { name: "Fermer" })).not.toBeInTheDocument();
  });

  it("keeps the code typed after a wrong one, and counts down after too many", async () => {
    // GIVEN
    vi.useFakeTimers();
    let calls = 0;
    removing({
      [REMOVE]: () => {
        calls += 1;
        return calls === 1
          ? Response.json({ code: "wrong_security_code", detail: "x" }, { status: 409 })
          : Response.json({ code: "too_many_attempts", detail: "x", retry_after_s: 61 }, { status: 429 });
      },
    });
    renderDialog(MEMBER);
    type("code secret");

    // WHEN
    await tap();

    // THEN
    expect(screen.getByRole("alert")).toHaveTextContent("Le code de sécurité ne convient pas.");
    expect(screen.getByLabelText("Code de sécurité")).toHaveValue("code secret");

    // WHEN
    await tap();

    // THEN
    expect(screen.getByRole("alert")).toHaveTextContent("Trop d'essais.");
    expect(screen.getByText("Nouvel essai possible dans 1 min 1 s.")).toBeInTheDocument();
    expect(confirm()).toBeDisabled();
    await act(() => vi.advanceTimersByTimeAsync(61_000));
    expect(confirm()).toBeEnabled();
  });

  it("waits a minute for the answer, and sends one request for a double tap", async () => {
    vi.useFakeTimers();
    const sent = removing({ [REMOVE]: () => new Promise<Response>(() => {}) });
    renderDialog(ADMIN, 1);

    await act(async () => {
      fireEvent.click(confirm());
      fireEvent.click(confirm());
      await vi.advanceTimersByTimeAsync(30_000);
    });

    expect(sent).toHaveLength(1);
    expect(screen.getByRole("status")).toHaveTextContent("cela peut prendre une minute");
    expect(screen.getByRole("button", { name: "Annuler" })).toBeDisabled();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("reads the state after a silence: the device is gone, it was removed", async () => {
    vi.useFakeTimers();
    removing({
      [REMOVE]: () => Promise.reject(new TypeError("down")),
      "GET /api/state": { body: makeState({ recipients: [A2, B] }) },
    });
    const { onClose } = renderDialog(ADMIN);

    await tap();

    expect(onClose).toHaveBeenCalledWith({ lastOfPerson: false });
  });

  it("says that it may have been done when the device is still there", async () => {
    vi.useFakeTimers();
    removing({ [REMOVE]: () => Promise.reject(new TypeError("down")), "GET /api/state": { body: STATE } });
    const { onClose } = renderDialog(ADMIN);

    await tap();

    expect(screen.getByRole("alert")).toHaveTextContent("a peut-être été retiré quand même");
    expect(onClose).not.toHaveBeenCalled();
  });

  it("shows the refusal of the babyphone when the app did not foresee it", async () => {
    vi.useFakeTimers();
    removing({ [REMOVE]: { status: 409, body: { code: "last_recipient", detail: "x" } } });
    renderDialog(ADMIN);

    await tap();

    expect(screen.getByRole("alert")).toHaveTextContent("C'est le dernier appareil qui reçoit les alertes");
  });

  it("follows the state: the Sieste starts and the device is the last recipient", () => {
    removing();
    const quiet = makePhone({ id: 2, name: "Tablette", person_id: 2, receives_alerts: false });
    const { brings } = renderDialog(ADMIN, 1, makeState({ recipients: [A, A2, quiet] }));
    const only = [A, { ...A2, receives_alerts: false }, quiet];

    brings(makeState({ mode: "sieste", service: "sieste", recipients: only }));

    expect(confirm()).toBeDisabled();
    expect(confirm()).toHaveAccessibleDescription(/Dernier appareil qui reçoit les alertes/);
  });

  it("follows the state: somebody else removed the device", () => {
    removing();
    const { brings, onClose } = renderDialog(ADMIN);

    brings(makeState({ recipients: [A2, B] }));

    expect(screen.getByText("Cet appareil n'est déjà plus dans le nid.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retirer" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Fermer" }));
    expect(onClose).toHaveBeenCalledWith(null);
  });

  it("waits longer than an ordinary request", async () => {
    vi.useFakeTimers();
    // Device 1 is this one: its removal is followed by a read of the state.
    removing({ "GET /api/state": { body: STATE } });
    const timeout = vi.spyOn(AbortSignal, "timeout");
    renderDialog(ADMIN);

    await tap();

    expect(timeout).toHaveBeenCalledWith(PAIRING_TIMEOUT_MS);
    timeout.mockRestore();
  });

  it("does not close while it sends", async () => {
    vi.useFakeTimers();
    removing({ [REMOVE]: () => new Promise<Response>(() => {}) });
    const { onClose } = renderDialog(ADMIN);
    await tap();

    // The Escape key.
    fireEvent(screen.getByRole("dialog"), new Event("cancel", { cancelable: true }));

    expect(onClose).not.toHaveBeenCalled();
  });
});
