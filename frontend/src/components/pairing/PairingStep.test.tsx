import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Platform } from "../../device/platform.ts";
import { fakePairingApi } from "../../test/fakePairing.ts";
import { PairingStep } from "./PairingStep.tsx";

const IPHONE_IN_SAFARI: Platform = { kind: "iphone", installed: false, iosNotInstalled: true };
const ANDROID_IN_CHROME: Platform = { kind: "android", installed: false, iosNotInstalled: false };
const DESKTOP: Platform = { kind: "desktop", installed: false, iosNotInstalled: false };

const RECOVER_LINK = "Je suis le super admin et je n'ai plus d'appareil";
const INSTALL_FIRST = "Installe d'abord Marmotte sur cet appareil";

function renderStep(platform: Platform = DESKTOP, nestExists = false) {
  fakePairingApi({ "GET /api/pairing": { body: { nest_exists: nestExists, setup_open: false } } });
  const onInstall = vi.fn();
  render(<PairingStep platform={platform} storage={localStorage} onPaired={vi.fn()} onInstall={onInstall} />);
  return { onInstall };
}

afterEach(() => {
  localStorage.clear();
});

describe("PairingStep", () => {
  it("tries again on request on the setup Wi-Fi, and says when the babyphone does not answer", async () => {
    // GIVEN the setup Wi-Fi open, then a babyphone out of reach, then back on the network of the place
    let answer: "setup" | "down" | "home" = "setup";
    fakePairingApi({
      "GET /api/pairing": () =>
        answer === "down"
          ? Promise.reject(new TypeError("down"))
          : Response.json({ nest_exists: true, setup_open: answer === "setup" }),
    });
    render(<PairingStep platform={DESKTOP} storage={localStorage} onPaired={vi.fn()} onInstall={vi.fn()} />);
    await screen.findByRole("heading", { name: "Choisis d'abord le Wi-Fi du lieu" });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    // WHEN
    answer = "down";
    fireEvent.click(screen.getByRole("button", { name: "Réessayer" }));

    // THEN
    expect(await screen.findByRole("alert")).toHaveTextContent("Le babyphone ne répond pas.");

    // WHEN
    answer = "home";
    fireEvent.click(screen.getByRole("button", { name: "Réessayer" }));

    // THEN
    expect(await screen.findByRole("heading", { name: "Rejoindre le nid" })).toBeInTheDocument();
  });

  it.each([false, true])("asks for the Wi-Fi of the place first on the setup Wi-Fi (nest: %s)", async (exists) => {
    // GIVEN the setup Wi-Fi open, then the babyphone on the network of the place
    let setupOpen = true;
    fakePairingApi({ "GET /api/pairing": () => Response.json({ nest_exists: exists, setup_open: setupOpen }) });
    render(<PairingStep platform={IPHONE_IN_SAFARI} storage={localStorage} onPaired={vi.fn()} onInstall={vi.fn()} />);

    // THEN no form, only the way to the page
    expect(await screen.findByRole("heading", { name: "Choisis d'abord le Wi-Fi du lieu" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Choisir le Wi-Fi" })).toHaveAttribute("href", "http://10.42.0.1/");
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();

    // WHEN the app comes back to the front
    setupOpen = false;
    fireEvent(document, new Event("visibilitychange"));

    // THEN the pairing is back
    await waitFor(() =>
      expect(screen.queryByRole("heading", { name: "Choisis d'abord le Wi-Fi du lieu" })).not.toBeInTheDocument(),
    );
  });

  it("creates the nest when there is none", async () => {
    // GIVEN no nest
    renderStep();

    // THEN the form of the creation, its title focused
    const title = await screen.findByRole("heading", { name: "Créer le nid" });
    await waitFor(() => expect(title).toHaveFocus());
    expect(screen.getByLabelText("Nom de l'appareil")).toHaveValue("PC");
  });

  it("joins the nest when there is one", async () => {
    // GIVEN a nest
    renderStep(DESKTOP, true);

    // THEN
    await waitFor(() => expect(screen.getByRole("heading", { name: "Rejoindre le nid" })).toHaveFocus());
    expect(screen.getByRole("button", { name: RECOVER_LINK })).toBeInTheDocument();
  });

  it("shows no form at random when the babyphone does not answer, and tries again", async () => {
    // GIVEN a babyphone that fails once
    let calls = 0;
    fakePairingApi({
      "GET /api/pairing": () => {
        calls += 1;
        return calls === 1
          ? Promise.reject(new TypeError("down"))
          : Response.json({ nest_exists: true, setup_open: false });
      },
    });
    render(<PairingStep platform={DESKTOP} storage={localStorage} onPaired={vi.fn()} onInstall={vi.fn()} />);

    // THEN
    expect(await screen.findByRole("alert")).toHaveTextContent("Le babyphone ne répond pas.");
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();

    // WHEN
    fireEvent.click(screen.getByRole("button", { name: "Réessayer" }));

    // THEN
    expect(await screen.findByRole("heading", { name: "Rejoindre le nid" })).toBeInTheDocument();
  });

  it("goes on to joining when somebody else created the nest while the form was open", async () => {
    // GIVEN no nest at first, then one by the time the form is sent
    fakePairingApi({
      "GET /api/pairing": { body: { nest_exists: false, setup_open: false } },
      "POST /api/pairing/nest": { status: 409, body: { code: "nest_exists", detail: "x" } },
    });
    render(<PairingStep platform={DESKTOP} storage={localStorage} onPaired={vi.fn()} onInstall={vi.fn()} />);
    await screen.findByRole("heading", { name: "Créer le nid" });
    for (const [label, value] of [
      ["Code de l'étiquette", "ABCDEFGHJK"],
      ["Nom du nid", "Test burrow"],
      ["Code de sécurité", "code secret"],
      ["Code de sécurité, encore une fois", "code secret"],
      ["Ton prénom", "Parent B"],
      ["Nom de l'appareil", "Salon"],
    ]) {
      fireEvent.change(screen.getByLabelText(label), { target: { value } });
    }

    // WHEN
    fireEvent.click(screen.getByRole("button", { name: "Créer" }));

    // THEN the form of joining, which says why, the name of the device kept
    await waitFor(() => expect(screen.getByRole("heading", { name: "Rejoindre le nid" })).toHaveFocus());
    expect(screen.getByRole("alert")).toHaveTextContent("Le nid existe déjà : rejoins-le.");
    expect(screen.getByLabelText("Nom de l'appareil")).toHaveValue("Salon");
  });

  it.each([IPHONE_IN_SAFARI, ANDROID_IN_CHROME])("$kind not installed cannot create the nest", async (platform) => {
    // GIVEN no nest, on a phone in its browser
    const { onInstall } = renderStep(platform);

    // THEN the installation comes first, with a way back to it
    expect(await screen.findByRole("heading", { name: INSTALL_FIRST })).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Revenir à l'installation" }));
    expect(onInstall).toHaveBeenCalledTimes(1);
  });

  it("an iPhone in Safari may join, and is told what it costs; the super admin cannot come back there", async () => {
    // GIVEN a nest, on an iPhone in Safari
    renderStep(IPHONE_IN_SAFARI, true);

    // THEN joining is possible, with the warning
    expect(await screen.findByRole("heading", { name: "Rejoindre le nid" })).toBeInTheDocument();
    expect(screen.getByText(/sera à appairer à part/)).toBeInTheDocument();

    // WHEN the super admin asks to come back
    fireEvent.click(screen.getByRole("button", { name: RECOVER_LINK }));

    // THEN the installation comes first, and one can go back to joining
    expect(screen.getByRole("heading", { name: INSTALL_FIRST })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retour" }));
    expect(screen.getByRole("heading", { name: "Rejoindre le nid" })).toBeInTheDocument();
  });

  /** A nest that can be wiped or go silent after the first reading, and a way in that answers `post`. */
  function renderWipeable(post: () => Response | Promise<Response>) {
    const nest = { exists: true, silent: false, reads: 0 };
    fakePairingApi({
      "GET /api/pairing": () => {
        nest.reads += 1;
        return nest.silent
          ? Promise.reject(new TypeError("down"))
          : Response.json({ nest_exists: nest.exists, setup_open: false });
      },
      "POST /api/pairing/join": post,
      "POST /api/pairing/recover": post,
    });
    render(<PairingStep platform={DESKTOP} storage={localStorage} onPaired={vi.fn()} onInstall={vi.fn()} />);
    return nest;
  }

  const refused = () => Response.json({ code: "pairing_refused", detail: "x" }, { status: 409 });

  function fill(fields: [string, string][]): void {
    for (const [label, value] of fields) {
      fireEvent.change(screen.getByLabelText(label), { target: { value } });
    }
  }

  async function tryToJoin(): Promise<void> {
    await screen.findByRole("heading", { name: "Rejoindre le nid" });
    fill([
      ["Nom du nid", "Test burrow"],
      ["Code de sécurité", "code secret"],
      ["Code d'invitation", "ABC234"],
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Rejoindre" }));
  }

  async function comeBack(): Promise<void> {
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
  }

  it("a refused join on a wiped nest proposes to create it", async () => {
    // GIVEN the form of joining, and a nest wiped since
    const nest = renderWipeable(refused);
    await screen.findByRole("heading", { name: "Rejoindre le nid" });
    nest.exists = false;

    // WHEN
    await tryToJoin();

    // THEN
    expect(await screen.findByRole("heading", { name: "Créer le nid" })).toBeInTheDocument();
  });

  it("a refused return on a wiped nest proposes to create it", async () => {
    // GIVEN the return of the super admin, and a nest wiped since
    const nest = renderWipeable(refused);
    fireEvent.click(await screen.findByRole("button", { name: RECOVER_LINK }));
    nest.exists = false;

    // WHEN
    fill([
      ["Code de l'étiquette", "ABCDEFGHJK"],
      ["Code de sécurité", "code secret"],
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Revenir dans le nid" }));

    // THEN
    expect(await screen.findByRole("heading", { name: "Créer le nid" })).toBeInTheDocument();
  });

  it.each([
    { second: "says the nest is still there", silent: false },
    { second: "does not come", silent: true },
  ])("keeps the refusal and what was typed when the second reading $second", async ({ silent }) => {
    // GIVEN
    const nest = renderWipeable(refused);
    await screen.findByRole("heading", { name: "Rejoindre le nid" });
    nest.silent = silent;

    // WHEN
    await tryToJoin();

    // THEN
    await vi.waitFor(() => expect(nest.reads).toBe(2));
    await act(async () => {});
    expect(screen.getByRole("alert")).toHaveTextContent("ne convient pas");
    expect(screen.getByLabelText("Nom du nid")).toHaveValue("Test burrow");
    expect(screen.queryByText("Le babyphone ne répond pas.")).not.toBeInTheDocument();
  });

  it("reads the nest again when the app comes back to the front", async () => {
    // GIVEN the form of joining, and a nest wiped while the app was in the background
    const nest = renderWipeable(refused);
    await screen.findByRole("heading", { name: "Rejoindre le nid" });
    nest.exists = false;

    // WHEN
    await comeBack();

    // THEN
    expect(await screen.findByRole("heading", { name: "Créer le nid" })).toBeInTheDocument();
  });

  it("while a request is sent, the form stays: no link, and no second reading", async () => {
    // GIVEN a join without answer yet, and a nest wiped meanwhile
    let answer: (response: Response) => void = () => {};
    const post = vi.fn(() => new Promise<Response>((resolve) => (answer = resolve)));
    const nest = renderWipeable(post);
    await tryToJoin();
    nest.exists = false;

    // WHEN
    await comeBack();

    // THEN
    expect(screen.getByRole("button", { name: RECOVER_LINK })).toBeDisabled();
    expect(nest.reads).toBe(1);

    // WHEN the answer comes, the way is open again
    await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    nest.exists = true;
    await act(async () => answer(refused()));
    await vi.waitFor(() => expect(screen.getByRole("button", { name: RECOVER_LINK })).toBeEnabled());

    // AND « Retour » of the return waits the same way
    fireEvent.click(screen.getByRole("button", { name: RECOVER_LINK }));
    fill([
      ["Code de l'étiquette", "ABCDEFGHJK"],
      ["Code de sécurité", "code secret"],
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Revenir dans le nid" }));
    expect(screen.getByRole("button", { name: "Retour" })).toBeDisabled();
    await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(2));
    await act(async () => answer(refused()));
    await vi.waitFor(() => expect(screen.getByRole("button", { name: "Retour" })).toBeEnabled());
  });

  it("an Android phone in its browser joins without that warning: it shares its cookie with the installed app", async () => {
    // GIVEN, WHEN
    renderStep(ANDROID_IN_CHROME, true);

    // THEN
    await screen.findByRole("heading", { name: "Rejoindre le nid" });
    expect(screen.queryByText(/sera à appairer à part/)).not.toBeInTheDocument();
  });

  /** A babyphone that answers each reading of the nest when the test says: `answer(n, exists)`, `null` fails it. */
  function heldReadings() {
    const held: ((exists: boolean | null) => void)[] = [];
    fakePairingApi({
      "GET /api/pairing": () =>
        new Promise<Response>((resolve, reject) => {
          held.push((exists) =>
            exists === null
              ? reject(new TypeError("down"))
              : resolve(Response.json({ nest_exists: exists, setup_open: false })),
          );
        }),
    });
    render(<PairingStep platform={DESKTOP} storage={localStorage} onPaired={vi.fn()} onInstall={vi.fn()} />);
    const turn = () => act(() => new Promise<void>((done) => setTimeout(done, 0)));
    return {
      held,
      turn,
      answer: async (reading: number, exists: boolean | null) => {
        held[reading]?.(exists);
        await turn();
      },
      back: async () => {
        document.dispatchEvent(new Event("visibilitychange"));
        await turn();
      },
    };
  }

  it("keeps the form when an earlier reading fails late", async () => {
    // GIVEN a first reading still out, and a second one that answered
    const { answer, back, turn } = heldReadings();
    await turn();
    await back();
    await answer(1, true);

    // WHEN
    await answer(0, null);

    // THEN
    expect(screen.getByRole("heading", { name: "Rejoindre le nid" })).toBeInTheDocument();
    expect(screen.queryByText("Le babyphone ne répond pas.")).not.toBeInTheDocument();
  });

  it("keeps the latest reading asked, whatever the order of the answers", async () => {
    const { answer, back, turn } = heldReadings();
    await turn();
    await answer(0, false);
    await screen.findByRole("heading", { name: "Créer le nid" });
    await back();
    await back();

    await answer(2, true);
    await answer(1, false);

    expect(screen.getByRole("heading", { name: "Rejoindre le nid" })).toBeInTheDocument();
  });

  it("says why the form changed when the nest appears while « Créer le nid » is shown", async () => {
    const { answer, back, turn } = heldReadings();
    await turn();
    await answer(0, false);
    await screen.findByRole("heading", { name: "Créer le nid" });
    await back();

    await answer(1, true);

    expect(screen.getByRole("heading", { name: "Rejoindre le nid" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Le nid existe déjà : rejoins-le.");
  });

  it("waits for the latest reading when an earlier one fails", async () => {
    const { answer, back, turn } = heldReadings();
    await turn();
    await back();

    await answer(0, null);

    expect(screen.getByRole("status")).toHaveTextContent("Recherche du babyphone…");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
