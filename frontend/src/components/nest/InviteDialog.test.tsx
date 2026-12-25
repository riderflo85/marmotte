import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { NestOut, PhoneOut } from "../../api/generated";
import { useFakeApi } from "../../test/fakeApi.ts";
import { makeNest, makePhone } from "../../test/stateFixture.ts";
import { InviteDialog } from "./InviteDialog.tsx";

const PEOPLE = [
  { id: 1, name: "Parent A", is_admin: true },
  { id: 2, name: "Parent B", is_admin: false },
];
const ADMIN = makeNest({ people: PEOPLE });
const MEMBER = makeNest({ people: PEOPLE, phone_id: 2, person_id: 2, is_admin: false });
const A = makePhone({ id: 1, name: "iPhone", person_id: 1 });
const B = makePhone({ id: 2, name: "Tablette", person_id: 2 });
const INVITATION = { code: "ABC234", expires_in_s: 300, app_url: "https://marmotte.example" };
const NEW_PERSON = "Une autre personne";

/** A babyphone that invites: `sent` lists the bodies it got. */
function inviting(answer: () => Response = () => Response.json(INVITATION, { status: 201 })) {
  const sent: unknown[] = [];
  // eslint-disable-next-line react-hooks/rules-of-hooks -- test helper, not a hook
  useFakeApi({
    "POST /api/nest/invitations": async (request) => {
      sent.push(await request.json());
      return answer();
    },
  });
  return sent;
}

function renderDialog(nest: NestOut = ADMIN, devices: PhoneOut[] = [A, B]) {
  const onClose = vi.fn();
  const queryClient = new QueryClient();
  const dialog = (list: PhoneOut[]) => (
    <QueryClientProvider client={queryClient}>
      <InviteDialog nest={nest} devices={list} onClose={onClose} />
    </QueryClientProvider>
  );
  const view = render(dialog(devices));
  return { onClose, devices: (list: PhoneOut[]) => view.rerender(dialog(list)) };
}

/** A click, then the time for the request and its answer. */
async function tap(name: string | RegExp): Promise<void> {
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name }));
    await vi.advanceTimersByTimeAsync(50);
  });
}

async function pass(ms: number): Promise<void> {
  await act(() => vi.advanceTimersByTimeAsync(ms));
}

function choose(name: string): void {
  fireEvent.click(screen.getByRole("radio", { name }));
}

const submit = () => screen.getByRole("button", { name: "Afficher le code" });

beforeEach(() => {
  // jsdom draws no canvas, and says so at each call.
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("InviteDialog", () => {
  it("offers the person of the super admin to them only", () => {
    // GIVEN a member
    renderDialog(MEMBER);

    // THEN
    expect(screen.queryByRole("radio", { name: "Parent A" })).not.toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Parent B" })).toBeInTheDocument();
  });

  it("offers every person to the super admin", () => {
    renderDialog(ADMIN);
    expect(screen.getByRole("radio", { name: "Parent A" })).toBeInTheDocument();
  });

  it("asks whether the device is one more or replaces another, and waits for the answer", async () => {
    // GIVEN
    vi.useFakeTimers();
    const sent = inviting();
    renderDialog();
    expect(submit()).toBeDisabled();

    // WHEN a person with a device is chosen
    choose("Parent B");

    // THEN neither answer is chosen for the parent
    expect(submit()).toBeDisabled();
    choose("Il remplace « Tablette »");

    // WHEN
    await tap("Afficher le code");

    // THEN
    expect(sent).toEqual([{ person_id: 2, replaces_id: 2 }]);
  });

  it("sends one more device of a person, once for a double tap", async () => {
    // GIVEN
    vi.useFakeTimers();
    const sent = inviting();
    renderDialog();
    choose("Parent B");
    choose("C'est un appareil en plus");

    // WHEN
    await act(async () => {
      fireEvent.click(submit());
      fireEvent.click(submit());
      await vi.advanceTimersByTimeAsync(50);
    });

    // THEN
    expect(sent).toEqual([{ person_id: 2 }]);
  });

  it("shows the QR code, the code in large, and its time left", async () => {
    // GIVEN
    vi.useFakeTimers();
    const sent = inviting();
    renderDialog();
    choose(NEW_PERSON);
    fireEvent.change(screen.getByLabelText("Prénom ou surnom"), { target: { value: " Parent C " } });

    // WHEN
    await tap("Afficher le code");

    // THEN
    expect(sent).toEqual([{ person_name: "Parent C" }]);
    expect(screen.getByRole("img", { name: "QR code de l'adresse de Marmotte" })).toBeInTheDocument();
    expect(screen.getByText("ABC 234")).toBeInTheDocument();
    expect(screen.getByText("https://marmotte.example")).toBeInTheDocument();
    expect(screen.getByText("Valable encore 5 min 0 s")).toBeInTheDocument();
    await pass(61_000);
    expect(screen.getByText("Valable encore 3 min 59 s")).toBeInTheDocument();
  });

  it("says that the code expired, and draws a new one", async () => {
    // GIVEN a code on the screen
    vi.useFakeTimers();
    const sent = inviting();
    renderDialog();
    choose("Parent B");
    choose("C'est un appareil en plus");
    await tap("Afficher le code");

    // WHEN its time is over
    await pass(300_000);

    // THEN
    expect(screen.getByRole("alert")).toHaveTextContent("Ce code a expiré");
    expect(screen.queryByText("ABC 234")).not.toBeInTheDocument();

    // WHEN
    await tap("Nouveau code");

    // THEN
    expect(sent).toEqual([{ person_id: 2 }, { person_id: 2 }]);
    expect(screen.getByText("ABC 234")).toBeInTheDocument();
  });

  it("goes back to the choice when a new code is refused", async () => {
    // GIVEN a person who left before the new code was asked
    vi.useFakeTimers();
    let calls = 0;
    inviting(() => {
      calls += 1;
      return calls === 1
        ? Response.json(INVITATION, { status: 201 })
        : Response.json({ code: "not_found", detail: "x" }, { status: 404 });
    });
    renderDialog();
    choose("Parent B");
    choose("C'est un appareil en plus");
    await tap("Afficher le code");
    await pass(300_000);

    // WHEN
    await tap("Nouveau code");

    // THEN
    expect(screen.getByRole("alert")).toHaveTextContent("Introuvable");
    expect(submit()).toBeInTheDocument();
  });

  it.each([
    ["one more device", "C'est un appareil en plus", [A, B, makePhone({ id: 3, name: "PC", person_id: 2 })]],
    ["a replacement", "Il remplace « Tablette »", [A, makePhone({ id: 3, name: "PC", person_id: 2 })]],
  ])("says who joined and hides the code, for %s", async (_case, answer, after) => {
    // GIVEN
    vi.useFakeTimers();
    inviting();
    const { devices } = renderDialog();
    choose("Parent B");
    choose(answer);
    await tap("Afficher le code");

    // WHEN the state brings the new device
    devices(after);

    // THEN
    expect(screen.getByRole("heading", { name: "PC a rejoint le nid" })).toBeInTheDocument();
    expect(screen.queryByText("ABC 234")).not.toBeInTheDocument();
    // AND it stays said, whatever the state does next
    devices([A]);
    expect(screen.getByRole("heading", { name: "PC a rejoint le nid" })).toBeInTheDocument();
  });

  it("offers the numbered name when the name is taken", async () => {
    // GIVEN
    vi.useFakeTimers();
    inviting(() => Response.json({ code: "name_taken", detail: "x", suggested_name: "Parent B (1)" }, { status: 409 }));
    renderDialog();
    choose(NEW_PERSON);
    fireEvent.change(screen.getByLabelText("Prénom ou surnom"), { target: { value: "Parent B" } });

    // WHEN
    await tap("Afficher le code");

    // THEN the typed name stays
    expect(screen.getByRole("alert")).toHaveTextContent("Une personne du nid porte déjà ce nom");
    expect(screen.getByLabelText("Prénom ou surnom")).toHaveValue("Parent B");

    // WHEN
    await tap("Utiliser « Parent B (1) »");

    // THEN
    expect(screen.getByLabelText("Prénom ou surnom")).toHaveValue("Parent B (1)");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it.each([
    ["a person is chosen", () => choose("Parent B")],
    [
      "the name is edited",
      () => fireEvent.change(screen.getByLabelText("Prénom ou surnom"), { target: { value: "P" } }),
    ],
  ])("forgets the suggested name when %s", async (_case, change) => {
    vi.useFakeTimers();
    inviting(() => Response.json({ code: "name_taken", detail: "x", suggested_name: "Parent B (1)" }, { status: 409 }));
    renderDialog();
    choose(NEW_PERSON);
    fireEvent.change(screen.getByLabelText("Prénom ou surnom"), { target: { value: "Parent B" } });
    await tap("Afficher le code");

    change();

    expect(screen.queryByRole("button", { name: /^Utiliser/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it.each([
    ["the device to replace was removed", "Il remplace « Tablette »", [A, makePhone({ id: 4, person_id: 2 })], false],
    ["the invited person left", "C'est un appareil en plus", [A], true],
  ])("goes back to the choice when %s", async (_case, answer, after, left) => {
    // GIVEN a code on the screen, for a person with two devices or one
    vi.useFakeTimers();
    inviting();
    const before = left ? [A, B] : [A, B, makePhone({ id: 4, person_id: 2 })];
    const { devices } = renderDialog(ADMIN, before);
    choose("Parent B");
    choose(answer);
    await tap("Afficher le code");

    // WHEN the state no longer has what the invitation needs, and nobody joined
    devices(after);

    // THEN
    expect(screen.getByRole("alert")).toHaveTextContent("Cette invitation n'est plus valable");
    expect(screen.queryByText("ABC 234")).not.toBeInTheDocument();
    expect(submit()).toBeDisabled();
  });

  it("names the device to remove when the nest is full", async () => {
    vi.useFakeTimers();
    inviting(() => Response.json({ code: "nest_full", detail: "x", phone_name: "Tablette" }, { status: 409 }));
    renderDialog();
    choose("Parent B");
    choose("C'est un appareil en plus");

    await tap("Afficher le code");

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Le nid a déjà 6 appareils. Tablette n'a pas ouvert Marmotte depuis le plus longtemps : retire-le",
    );
  });

  describe("sharing", () => {
    /** The dialog with its code on the screen, on a device whose `navigator` has `abilities`. */
    async function shown(abilities: object) {
      vi.useFakeTimers();
      vi.stubGlobal("navigator", abilities);
      // jsdom draws no canvas.
      vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
        fillRect: () => {},
      } as unknown as CanvasRenderingContext2D);
      vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation((done) =>
        done(new Blob(["png"], { type: "image/png" })),
      );
      inviting();
      renderDialog();
      choose("Parent B");
      choose("C'est un appareil en plus");
      await tap("Afficher le code");
    }

    it("hands the link or the image to the share sheet, never the code", async () => {
      // GIVEN
      const share = vi.fn().mockResolvedValue(undefined);
      await shown({ share, canShare: () => true });
      expect(screen.getByText(/il n'est pas dans le partage/)).toBeInTheDocument();

      // WHEN
      await tap("Partager");
      await tap("Le lien");
      await tap("Le QR code");

      // THEN
      expect(share.mock.calls.map(([data]) => Object.keys(data as object).sort())).toEqual([
        ["text", "url"],
        ["files", "text"],
      ]);
      expect(JSON.stringify(share.mock.calls)).not.toMatch(/ABC|Test burrow/);
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });

    it("opens the share sheet once for a double tap", async () => {
      const share = vi.fn(() => new Promise<void>(() => {}));
      await shown({ share });

      await tap("Partager");
      await tap("Partager");

      expect(share).toHaveBeenCalledOnce();
    });

    it("shows nothing when the sheet is closed, and a sentence when the share fails", async () => {
      const share = vi
        .fn()
        .mockRejectedValueOnce(new DOMException("closed", "AbortError"))
        .mockRejectedValueOnce(new DOMException("no", "NotAllowedError"));
      await shown({ share });

      await tap("Partager");
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();

      await tap("Partager");
      expect(screen.getByRole("alert")).toHaveTextContent("Le partage n'a pas marché");
    });

    it("copies the link without Web Share, and says it", async () => {
      const writeText = vi.fn().mockResolvedValue(undefined);
      await shown({ clipboard: { writeText } });

      await tap("Copier le lien");

      expect(writeText).toHaveBeenCalledWith("https://marmotte.example");
      expect(screen.getByRole("status")).toHaveTextContent("Lien copié.");
    });

    it("leaves the address on the screen when the copy fails too", async () => {
      await shown({});

      await tap("Copier le lien");

      expect(screen.getByRole("alert")).toHaveTextContent("Le lien n'a pas pu être copié");
      expect(screen.getByText("https://marmotte.example")).toBeInTheDocument();
    });
  });
});
