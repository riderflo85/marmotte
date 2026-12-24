import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { FakeRoute } from "../../test/fakeApi.ts";
import { fakePairingApi } from "../../test/fakePairing.ts";
import { RecoverForm } from "./RecoverForm.tsx";

function renderForm(post: FakeRoute, routes: Record<string, FakeRoute> = {}) {
  fakePairingApi({ "POST /api/pairing/recover": post, ...routes });
  const onPaired = vi.fn();
  render(<RecoverForm deviceName="PC" onDeviceName={vi.fn()} onPaired={onPaired} onBack={vi.fn()} />);
  fireEvent.change(screen.getByLabelText("Code de l'étiquette"), { target: { value: "ABCDEFGHJK" } });
  fireEvent.change(screen.getByLabelText("Code de sécurité"), { target: { value: " code secret " } });
  return { onPaired };
}

const submit = (): HTMLElement => screen.getByRole("button", { name: "Revenir dans le nid" });

describe("RecoverForm", () => {
  it("brings the super admin back", async () => {
    // GIVEN
    let body: unknown;
    const { onPaired } = renderForm(async (request) => {
      body = await request.json();
      return Response.json({ phone_id: 5, receives_alerts: false }, { status: 201 });
    });

    // WHEN
    fireEvent.click(submit());

    // THEN
    await vi.waitFor(() => expect(onPaired).toHaveBeenCalledWith({ phone_id: 5, receives_alerts: false }));
    expect(body).toEqual({ label_code: "ABCDEFGHJK", security_code: " code secret ", device_name: "PC" });
  });

  it("does not say which of the two codes is wrong", async () => {
    // GIVEN
    renderForm({ status: 409, body: { code: "pairing_refused", detail: "x" } });

    // WHEN
    fireEvent.click(submit());

    // THEN
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Le code de l'étiquette ou le code de sécurité ne convient pas.",
    );
  });

  it("after a silence, does not promise that trying again is harmless", async () => {
    // GIVEN no answer, and a device the babyphone does not know
    renderForm(() => Promise.reject(new DOMException("slow", "TimeoutError")), {
      "GET /api/state": { status: 401, body: { code: "not_paired", detail: "x" } },
    });

    // WHEN
    fireEvent.click(submit());

    // THEN
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "La demande a peut-être abouti quand même : tu peux réessayer, puis vérifier la liste des appareils : il peut y en avoir un en trop, ou un ancien remplacé.",
    );
  });
});
