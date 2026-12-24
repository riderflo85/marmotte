import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PAIRING_TIMEOUT_MS } from "../../api/client.ts";
import type { FakeRoute } from "../../test/fakeApi.ts";
import { fakePairingApi } from "../../test/fakePairing.ts";
import { CreateNestForm } from "./CreateNestForm.tsx";

const SECURITY = " code secret ";

/** Renders the form of the creation; `post` answers `POST /api/pairing/nest`. */
function renderForm(post: FakeRoute, routes: Record<string, FakeRoute> = {}) {
  fakePairingApi({ "POST /api/pairing/nest": post, ...routes });
  const onPaired = vi.fn();
  const onNestExists = vi.fn();
  render(<CreateNestForm deviceName="PC" onDeviceName={vi.fn()} onPaired={onPaired} onNestExists={onNestExists} />);
  return { onPaired, onNestExists };
}

function type(label: string, value: string): void {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

function fill(again = SECURITY): void {
  type("Code de l'étiquette", "abcde-fghjk");
  type("Nom du nid", "Test burrow");
  type("Code de sécurité", SECURITY);
  type("Code de sécurité, encore une fois", again);
  type("Ton prénom", "Parent A");
}

const submit = (): HTMLElement => screen.getByRole("button", { name: "Créer" });

afterEach(() => {
  vi.useRealTimers();
  localStorage.clear();
});

describe("CreateNestForm", () => {
  it("takes the codes as they must be typed", () => {
    // GIVEN
    renderForm({ status: 201, body: {} });

    // THEN the security code is hidden until « Afficher », and the drawn code is typed in capitals
    const secret = screen.getByLabelText("Code de sécurité");
    expect(secret).toHaveAttribute("type", "password");
    expect(secret).toHaveAttribute("autocomplete", "off");
    expect(secret).toHaveAttribute("autocapitalize", "none");
    expect(screen.getByRole("button", { name: "Afficher : Code de sécurité, encore une fois" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Afficher : Code de sécurité" }));
    expect(secret).toHaveAttribute("type", "text");
    expect(screen.getByLabelText("Code de l'étiquette")).toHaveAttribute("autocapitalize", "characters");
  });

  it("asks everything before it sends, and drops what the babyphone refuses in a name", () => {
    // GIVEN
    renderForm({ status: 201, body: {} });
    expect(submit()).toBeDisabled();
    fill();
    expect(submit()).toBeEnabled();

    // WHEN a name is pasted with control characters, too long
    type("Nom du nid", `a\tb\u0085\u2028${"x".repeat(50)}`);

    // THEN
    expect(screen.getByLabelText("Nom du nid")).toHaveValue(`ab${"x".repeat(38)}`);
    type("Code de sécurité", "court");
    expect(submit()).toBeDisabled();
  });

  it("asks the security code twice", () => {
    // GIVEN two codes that differ by a space
    const post = vi.fn(() => Response.json({}, { status: 201 }));
    renderForm(post);
    fill(SECURITY.trim());

    // WHEN
    fireEvent.click(submit());

    // THEN
    expect(screen.getByRole("alert")).toHaveTextContent("Les deux codes de sécurité ne sont pas pareils.");
    expect(post).not.toHaveBeenCalled();
  });

  it("sends one request for a double tap, the security code as typed, and says it is working", async () => {
    // GIVEN a babyphone that does not answer yet
    let answer: (response: Response) => void = () => {};
    let body: unknown;
    const post = vi.fn(async (request: Request) => {
      body = await request.json();
      return new Promise<Response>((resolve) => (answer = resolve));
    });
    const { onPaired } = renderForm(post);
    fill();

    // WHEN
    fireEvent.click(submit());
    fireEvent.click(submit());

    // THEN
    expect(submit()).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent("cela peut prendre une minute");
    await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    expect(body).toEqual({
      label_code: "abcde-fghjk",
      nest_name: "Test burrow",
      security_code: SECURITY,
      person_name: "Parent A",
      device_name: "PC",
    });

    await act(async () => answer(Response.json({ phone_id: 1, receives_alerts: false }, { status: 201 })));
    await vi.waitFor(() => expect(onPaired).toHaveBeenCalledWith({ phone_id: 1, receives_alerts: false }));
    // Nothing secret is kept on the device.
    expect(JSON.stringify({ ...localStorage })).not.toContain("secret");
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("waits longer than an ordinary request", async () => {
    // GIVEN
    const timeout = vi.spyOn(AbortSignal, "timeout");
    renderForm({ status: 201, body: { phone_id: 1, receives_alerts: false } });
    fill();

    // WHEN
    fireEvent.click(submit());

    // THEN
    expect(PAIRING_TIMEOUT_MS).toBe(60_000);
    await vi.waitFor(() => expect(timeout).toHaveBeenCalledWith(PAIRING_TIMEOUT_MS));
    timeout.mockRestore();
  });

  it("says the label code is refused, and keeps what was typed", async () => {
    // GIVEN
    renderForm({ status: 409, body: { code: "pairing_refused", detail: "x" } });
    fill();

    // WHEN
    fireEvent.click(submit());

    // THEN
    expect(await screen.findByRole("alert")).toHaveTextContent("Le code de l'étiquette ne convient pas.");
    expect(screen.getByLabelText("Nom du nid")).toHaveValue("Test burrow");
    expect(screen.getByLabelText("Code de sécurité")).toHaveValue(SECURITY);
    expect(submit()).toBeEnabled();
  });

  it("leaves for joining when somebody else created the nest", async () => {
    // GIVEN
    const { onNestExists } = renderForm({ status: 409, body: { code: "nest_exists", detail: "x" } });
    fill();

    // WHEN
    fireEvent.click(submit());

    // THEN
    await vi.waitFor(() => expect(onNestExists).toHaveBeenCalledTimes(1));
  });

  it("greys the button and counts the wait down", async () => {
    // GIVEN a babyphone that asks to wait 2 min 5 s
    vi.useFakeTimers();
    renderForm({ status: 429, body: { code: "too_many_attempts", detail: "x", retry_after_s: 125 } });
    fill();

    // WHEN
    fireEvent.click(submit());
    await act(() => vi.advanceTimersByTimeAsync(0));

    // THEN
    expect(screen.getByRole("alert")).toHaveTextContent("Trop d'essais.");
    expect(screen.getByText("Nouvel essai possible dans 2 min 5 s.")).toBeInTheDocument();
    expect(submit()).toBeDisabled();
    await act(() => vi.advanceTimersByTimeAsync(66_000));
    expect(screen.getByText("Nouvel essai possible dans 59 s.")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(59_000));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(submit()).toBeEnabled();
  });

  it("never waits longer than asked, even when the clock of the phone goes back", async () => {
    // GIVEN a wait of 2 min 5 s, begun 5 s ago
    vi.useFakeTimers();
    renderForm({ status: 429, body: { code: "too_many_attempts", detail: "x", retry_after_s: 125 } });
    fill();
    fireEvent.click(submit());
    await act(() => vi.advanceTimersByTimeAsync(5_000));

    // WHEN the clock goes back an hour
    vi.setSystemTime(Date.now() - 3_600_000);
    await act(() => vi.advanceTimersByTimeAsync(1_000));

    // THEN
    expect(screen.getByText("Nouvel essai possible dans 2 min 5 s.")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(126_000));
    expect(submit()).toBeEnabled();
  });

  it("after a silence, checks the pairing: paired all the same", async () => {
    // GIVEN no answer to the creation, and a state that answers
    const { onPaired } = renderForm(() => Promise.reject(new DOMException("slow", "TimeoutError")), {
      "GET /api/state": { body: {} },
    });
    fill();

    // WHEN
    fireEvent.click(submit());

    // THEN
    await vi.waitFor(() => expect(onPaired).toHaveBeenCalledWith(null));
  });

  it("after a silence, says plainly that it may have worked", async () => {
    // GIVEN no answer to the creation, and a device the babyphone does not know
    const { onPaired } = renderForm(() => Promise.reject(new DOMException("slow", "TimeoutError")), {
      "GET /api/state": { status: 401, body: { code: "not_paired", detail: "x" } },
    });
    fill();

    // WHEN
    fireEvent.click(submit());

    // THEN
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Le babyphone n'a pas répondu et cet appareil n'est pas appairé. La demande a peut-être abouti quand même : si le nouvel essai dit que le nid existe, reviens avec « Je suis le super admin et je n'ai plus d'appareil ».",
    );
    expect(submit()).toBeEnabled();
    expect(onPaired).not.toHaveBeenCalled();
  });
});
