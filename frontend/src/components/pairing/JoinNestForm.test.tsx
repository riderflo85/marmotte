import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { FakeRoute } from "../../test/fakeApi.ts";
import { fakePairingApi } from "../../test/fakePairing.ts";
import { JoinNestForm } from "./JoinNestForm.tsx";

function renderForm(post: FakeRoute, routes: Record<string, FakeRoute> = {}) {
  fakePairingApi({ "POST /api/pairing/join": post, ...routes });
  const onPaired = vi.fn();
  render(<JoinNestForm deviceName="PC" onDeviceName={vi.fn()} onPaired={onPaired} />);
  for (const [label, value] of [
    ["Nom du nid", " Test burrow "],
    ["Code de sécurité", " code secret "],
    ["Code d'invitation", "abc234"],
  ]) {
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  }
  return { onPaired };
}

function fakeApiOfSilence(): void {
  renderForm(() => Promise.reject(new DOMException("slow", "TimeoutError")), {
    "GET /api/state": { status: 401, body: { code: "not_paired", detail: "x" } },
  });
}

const submit = (): HTMLElement => screen.getByRole("button", { name: "Rejoindre" });

describe("JoinNestForm", () => {
  it("joins with the three elements and the name of the device", async () => {
    // GIVEN
    let body: unknown;
    const { onPaired } = renderForm(async (request) => {
      body = await request.json();
      return Response.json({ phone_id: 2, receives_alerts: true }, { status: 201 });
    });

    // WHEN
    fireEvent.click(submit());

    // THEN
    await vi.waitFor(() => expect(onPaired).toHaveBeenCalledWith({ phone_id: 2, receives_alerts: true }));
    expect(body).toEqual({
      nest_name: "Test burrow",
      security_code: " code secret ",
      invitation_code: "abc234",
      device_name: "PC",
    });
  });

  it("says that one of the three is wrong, without saying which, and that an invitation expires", async () => {
    // GIVEN
    renderForm({ status: 409, body: { code: "pairing_refused", detail: "x" } });
    expect(screen.getByText(/Une invitation dure 5 minutes/)).toBeInTheDocument();
    expect(screen.getByLabelText("Code d'invitation")).toHaveAttribute("autocapitalize", "characters");

    // WHEN
    fireEvent.click(submit());

    // THEN
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Le nom, le code de sécurité ou le code d'invitation ne convient pas.",
    );
    expect(screen.getByLabelText("Code d'invitation")).toHaveValue("abc234");
  });

  it("names the device to remove when the nest is full", async () => {
    // GIVEN
    renderForm({ status: 409, body: { code: "nest_full", detail: "x", phone_name: "Vieux téléphone" } });

    // WHEN
    fireEvent.click(submit());

    // THEN
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Le nid a déjà 6 appareils. Vieux téléphone n'a pas ouvert Marmotte depuis le plus longtemps : retire-le depuis un autre appareil.",
    );
  });

  it("after a silence, says that the invitation may be used", async () => {
    // GIVEN no answer, and a device the babyphone does not know
    fakeApiOfSilence();

    // WHEN
    fireEvent.click(submit());

    // THEN
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "La demande a peut-être abouti quand même : l'invitation est peut-être utilisée. Demandes-en une nouvelle, puis retire l'appareil en trop, s'il y en a un.",
    );
  });

  it("says something of an answer it does not know", async () => {
    // GIVEN
    renderForm({ status: 500 });

    // WHEN
    fireEvent.click(submit());

    // THEN
    expect(await screen.findByRole("alert")).toHaveTextContent("Le babyphone a refusé. Réessaie.");
  });
});
