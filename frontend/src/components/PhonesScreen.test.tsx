import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, onTestFinished, vi } from "vitest";

import type { PhoneOut, StateOut } from "../api/generated";
import { getNestQueryKey, getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { setSubscribed } from "../device/identity.ts";
import type { FakeRoute } from "../test/fakeApi.ts";
import { renderAppWithState } from "../test/renderAppWithState.tsx";
import { ringAlarm } from "../test/ringAlarm.ts";
import { makeNest, makePhone, makeState } from "../test/stateFixture.ts";
import { streamBrings, streamIs } from "../test/stream.ts";

/** What the babyphone refuses with: the body of the API (a sentence and a code), as a 409. */
const LAST_RECIPIENT_REFUSAL = { status: 409, body: { detail: "Last recipient.", code: "last_recipient" } };

/** The sentence that says why the last recipient cannot stop (F-32). */
const LAST_RECIPIENT_REASON =
  "Dernier appareil qui reçoit les alertes : il les garde tant que le babyphone est en service.";

const SALON = makePhone({ id: 1, name: "Salon" });
const CHAMBRE = makePhone({ id: 2, name: "Chambre" });

/** A babyphone in service (the Sieste), where `recipients` are the phones of the list. */
function inService(recipients: PhoneOut[]): StateOut {
  return makeState({ mode: "sieste", service: "sieste", recipients });
}

/** What a request to a phone sent: the key of its route and the body. */
type Sent = { key: string; body: unknown };

/** A route that records the body of each request (in `sent`) and answers with `answer` (the phone as it becomes). */
function recording(sent: Sent[], key: string, answer: (body: unknown) => Response): FakeRoute {
  return async (request) => {
    const text = await request.clone().text();
    const body: unknown = text === "" ? undefined : JSON.parse(text);
    sent.push({ key, body });
    return answer(body);
  };
}

/**
 * Renders the phones screen of a babyphone in the state `state`, with the routes the babyphone answers; `me` is the
 * identifier of this device (none of the list by default).
 */
async function renderPhones(state: StateOut | null, routes: Record<string, FakeRoute> = {}, me = 99) {
  const rendered = await renderAppWithState(state, {
    path: "/phones",
    routes: { "GET /api/nest": { body: makeNest({ phone_id: me }) }, ...routes },
  });
  await screen.findByRole("heading", { level: 1, name: "Appareils" });
  if (state !== null) {
    await waitFor(() => expect(rendered.queryClient.getQueryData(getNestQueryKey())).toBeDefined());
    // Query tells its observers on the next turn of the event loop.
    await act(() => new Promise<void>((resolve) => setTimeout(resolve, 0)));
  }
  return rendered;
}

/** The line of the list for the device called `name`. */
function rowOf(name: string): HTMLElement {
  const row = within(screen.getByRole("group", { name: "Appareils du babyphone" }))
    .getAllByRole("listitem")
    .find((item) => within(item).queryByText(name) !== null);
  if (row === undefined) {
    throw new Error(`No line for the device ${name}.`);
  }
  return row;
}

/** The switch « Reçoit les alertes » of the device called `name`. */
function switchOf(name: string): HTMLInputElement {
  // The whole accessible name: the label, then the device (the switches of the list are told apart by it).
  return within(rowOf(name)).getByRole<HTMLInputElement>("switch", { name: `Reçoit les alertes ${name}` });
}

/** The parent presses a button or flips a switch (the requests need a turn to move). */
async function press(element: HTMLElement): Promise<void> {
  await act(async () => {
    fireEvent.click(element);
    // Query tells its observers on the next turn of the event loop: the state it gives is on the screen after it.
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("PhonesScreen", () => {
  it("lists the devices of the babyphone, each with its switch", async () => {
    // GIVEN a babyphone that knows three devices, one of which does not receive the alerts
    await renderPhones(
      makeState({ recipients: [SALON, CHAMBRE, makePhone({ id: 3, name: "PC", receives_alerts: false })] }),
    );

    // THEN each one is listed with its own switch, set as the babyphone has it
    const list = screen.getByRole("group", { name: "Appareils du babyphone" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(3);
    expect(switchOf("Salon")).toBeChecked();
    expect(switchOf("Chambre")).toBeChecked();
    expect(switchOf("PC")).not.toBeChecked();
  });

  it("says so when the babyphone knows no device", async () => {
    // GIVEN a babyphone where no device registered yet
    await renderPhones(makeState({ recipients: [] }));

    // THEN there is no list, and the screen says why
    expect(screen.queryByRole("group", { name: "Appareils du babyphone" })).not.toBeInTheDocument();
    expect(screen.getByText(/Aucun appareil n'est enregistré/)).toBeInTheDocument();
  });

  it("marks this device", async () => {
    // GIVEN a device that the babyphone gave the identifier 2

    // WHEN the screen shows the list
    await renderPhones(makeState({ recipients: [SALON, CHAMBRE] }), {}, 2);

    // THEN only the line of this device says so
    expect(within(rowOf("Chambre")).getByText("(cet appareil)")).toBeInTheDocument();
    expect(within(rowOf("Salon")).queryByText("(cet appareil)")).not.toBeInTheDocument();
  });

  it("toggles a recipient", async () => {
    // GIVEN two devices that receive the alerts, and a babyphone that accepts the change
    const sent: Sent[] = [];
    const state = inService([SALON, CHAMBRE]);
    const { queryClient } = await renderPhones(state, {
      "PATCH /api/phones/2": recording(sent, "PATCH /api/phones/2", () =>
        Response.json({ ...CHAMBRE, receives_alerts: false }),
      ),
    });

    // WHEN the parent turns the alerts of the bedroom off
    await press(switchOf("Chambre"));

    // THEN the babyphone is asked to stop sending them there
    await waitFor(() => expect(sent).toEqual([{ key: "PATCH /api/phones/2", body: { receives_alerts: false } }]));
    // AND the answer is not written into the cache of the state: the change arrives with the stream
    expect(queryClient.getQueryData(getStateQueryKey())).toBe(state);
    expect(switchOf("Chambre")).toBeChecked();

    // WHEN the stream brings the new state
    await streamBrings(queryClient, inService([SALON, { ...CHAMBRE, receives_alerts: false }]));

    // THEN the switch follows
    expect(switchOf("Chambre")).not.toBeChecked();
  });

  it("turns the alerts of a device on", async () => {
    // GIVEN a device that does not receive the alerts
    const sent: Sent[] = [];
    await renderPhones(makeState({ recipients: [SALON, { ...CHAMBRE, receives_alerts: false }] }), {
      "PATCH /api/phones/2": recording(sent, "PATCH /api/phones/2", () => Response.json({ ...CHAMBRE })),
    });

    // WHEN the parent turns its switch on
    await press(switchOf("Chambre"));

    // THEN the babyphone is asked to send the alerts there
    await waitFor(() => expect(sent).toEqual([{ key: "PATCH /api/phones/2", body: { receives_alerts: true } }]));
  });

  it("the last recipient in service is greyed with the reason", async () => {
    // GIVEN a babyphone in service where only the living room receives the alerts
    await renderPhones(inService([SALON, { ...CHAMBRE, receives_alerts: false }]));

    // THEN its switch is greyed, and the reason is written under it and read with it
    const lastSwitch = switchOf("Salon");
    expect(lastSwitch).toBeDisabled();
    expect(within(rowOf("Salon")).getByText(LAST_RECIPIENT_REASON)).toBeInTheDocument();
    expect(lastSwitch).toHaveAccessibleDescription(LAST_RECIPIENT_REASON);
    // AND the other device is free to be turned on
    expect(switchOf("Chambre")).toBeEnabled();
    expect(within(rowOf("Chambre")).queryByText(LAST_RECIPIENT_REASON)).not.toBeInTheDocument();
  });

  it("the last recipient is free to stop when the babyphone is not in service", async () => {
    // GIVEN a babyphone in the setup where only the living room receives the alerts
    await renderPhones(makeState({ recipients: [SALON, { ...CHAMBRE, receives_alerts: false }] }));

    // THEN nothing is greyed, and no reason is given
    expect(switchOf("Salon")).toBeEnabled();
    expect(screen.queryByText(LAST_RECIPIENT_REASON)).not.toBeInTheDocument();
  });

  it("two recipients in service are both free to stop", async () => {
    // GIVEN a babyphone in service where two devices receive the alerts
    await renderPhones(inService([SALON, CHAMBRE]));

    // THEN neither is greyed
    expect(switchOf("Salon")).toBeEnabled();
    expect(switchOf("Chambre")).toBeEnabled();
  });

  it("an invalid subscription shows the badge", async () => {
    // GIVEN a device whose subscription the push service ended
    await renderPhones(
      makeState({ recipients: [SALON, makePhone({ id: 2, name: "Chambre", subscription_valid: false })] }),
    );

    // THEN its line says that it no longer receives the alerts, and what to do
    const row = rowOf("Chambre");
    expect(within(row).getByText("Ne peut pas recevoir les alertes")).toBeInTheDocument();
    expect(
      within(row).getByText("Ouvre Marmotte sur cet appareil pour activer les notifications."),
    ).toBeInTheDocument();
    // AND the line of a device that works has neither
    expect(within(rowOf("Salon")).queryByText("Ne peut pas recevoir les alertes")).not.toBeInTheDocument();
    expect(within(rowOf("Salon")).queryByText(/pour activer les notifications/)).not.toBeInTheDocument();
    // AND it is not this device: no link to the settings, they are not the way to bring it back
    expect(within(row).queryByRole("link")).not.toBeInTheDocument();
  });

  it("an invalid subscription on this device leads to the settings, where the notifications are switched on again", async () => {
    // GIVEN this device is the phone 2, its notifications on here, and the push service ended its subscription
    vi.stubGlobal("Notification", { permission: "granted" });
    onTestFinished(() => {
      vi.unstubAllGlobals();
    });
    setSubscribed(localStorage);
    await renderPhones(
      makeState({ recipients: [SALON, makePhone({ id: 2, name: "Chambre", subscription_valid: false })] }),
      {},
      2,
    );

    // THEN its line has the badge, and a link to the settings instead of the advice to open the app on it
    const row = rowOf("Chambre");
    expect(within(row).getByText("Ne peut pas recevoir les alertes")).toBeInTheDocument();
    expect(within(row).getByRole("link", { name: "Active les notifications dans les Réglages" })).toHaveAttribute(
      "href",
      "/settings",
    );
    expect(within(row).queryByText(/Ouvre Marmotte sur cet appareil/)).not.toBeInTheDocument();
  });

  it("take the alerts uses this device", async () => {
    // GIVEN this device is the phone 2 of the babyphone, and the babyphone accepts
    const sent: Sent[] = [];
    const state = makeState({ recipients: [SALON, CHAMBRE] });
    const { queryClient } = await renderPhones(
      state,
      {
        "POST /api/phones/take-alerts": recording(sent, "POST /api/phones/take-alerts", () =>
          Response.json([{ ...SALON, receives_alerts: false }, CHAMBRE]),
        ),
      },
      2,
    );

    // WHEN the parent takes the alerts
    const take = screen.getByRole("button", { name: "Je prends les alertes" });
    expect(take).toBeEnabled();
    await press(take);

    // THEN the babyphone is asked, with no identifier: it knows which device calls
    await waitFor(() => expect(sent).toEqual([{ key: "POST /api/phones/take-alerts", body: undefined }]));
    // AND the cache of the state is left to the stream
    expect(queryClient.getQueryData(getStateQueryKey())).toBe(state);
  });

  it("take the alerts is greyed without notifications", async () => {
    // GIVEN this device, which the babyphone has no subscription of
    const me = makePhone({ id: 2, name: "Chambre", subscription_valid: false });
    const sent: Sent[] = [];
    await renderPhones(
      makeState({ recipients: [SALON, me] }),
      { "POST /api/phones/take-alerts": recording(sent, "POST /api/phones/take-alerts", () => Response.json([])) },
      2,
    );

    // THEN the button is greyed, and the reason is read with it
    const take = screen.getByRole("button", { name: "Je prends les alertes" });
    expect(take).toBeDisabled();
    expect(take).toHaveAccessibleDescription(/Active les notifications de cet appareil pour recevoir les alertes/);
    // AND the way to the notifications is a link to the settings
    expect(screen.getByRole("link", { name: "Aller aux réglages" })).toHaveAttribute("href", "/settings");

    // WHEN the parent presses it all the same
    await press(take);

    // THEN nothing is sent
    expect(sent).toEqual([]);
  });

  it("take the alerts is greyed while the list does not have this device", async () => {
    // GIVEN a device that the list of the babyphone does not have yet
    const sent: Sent[] = [];
    await renderPhones(
      makeState({ recipients: [SALON] }),
      {
        "POST /api/phones/take-alerts": recording(sent, "POST /api/phones/take-alerts", () => Response.json([])),
      },
      9,
    );

    // THEN the button is greyed, and the reason is read with it, alone
    const take = screen.getByRole("button", { name: "Je prends les alertes" });
    expect(take).toBeDisabled();
    expect(take).toHaveAccessibleDescription(/Le babyphone n'a pas encore dit quel est cet appareil\./);
    // AND no way to the settings, which could not help
    expect(screen.queryByRole("link", { name: "Aller aux réglages" })).not.toBeInTheDocument();
    // AND this device is not marked in the list
    expect(screen.queryByText("(cet appareil)")).not.toBeInTheDocument();

    // WHEN the parent presses it all the same
    await press(take);

    // THEN nothing is sent
    expect(sent).toEqual([]);
  });

  it("take the alerts is greyed when the subscription of this device no longer works", async () => {
    // GIVEN this device is the phone 2, its notifications on here, and the push service ended its subscription
    vi.stubGlobal("Notification", { permission: "granted" });
    onTestFinished(() => {
      vi.unstubAllGlobals();
    });
    setSubscribed(localStorage);
    const sent: Sent[] = [];
    await renderPhones(
      makeState({ recipients: [SALON, makePhone({ id: 2, name: "Chambre", subscription_valid: false })] }),
      {
        "POST /api/phones/take-alerts": recording(sent, "POST /api/phones/take-alerts", () => Response.json([])),
      },
      2,
    );

    // THEN the button is greyed, and the reason is read with it, with the way to the settings
    const take = screen.getByRole("button", { name: "Je prends les alertes" });
    expect(take).toBeDisabled();
    expect(take).toHaveAccessibleDescription(
      /Les notifications de cet appareil ne marchent plus : réactive-les dans les Réglages\./,
    );
    expect(screen.getByRole("link", { name: "Aller aux réglages" })).toHaveAttribute("href", "/settings");

    // WHEN the parent presses it all the same
    await press(take);

    // THEN nothing is sent
    expect(sent).toEqual([]);
  });

  it("take the alerts follows the notifications of this device when they come on", async () => {
    // GIVEN this device, whose notifications are not on yet
    const without = makePhone({ id: 2, name: "Chambre", subscription_valid: false });
    const { queryClient } = await renderPhones(makeState({ recipients: [SALON, without] }), {}, 2);
    const take = screen.getByRole("button", { name: "Je prends les alertes" });
    expect(take).toBeDisabled();

    // WHEN the babyphone has its subscription
    await streamBrings(queryClient, makeState({ recipients: [SALON, CHAMBRE] }));

    // THEN the button is free, and this device is marked
    expect(take).toBeEnabled();
    expect(within(rowOf("Chambre")).getByText("(cet appareil)")).toBeInTheDocument();
  });

  it("all devices sets every valid one", async () => {
    // GIVEN four devices: one already receives, two do not, and one has an invalid subscription
    const sent: Sent[] = [];
    const answer = (id: number) => () => Response.json({ id });
    await renderPhones(
      makeState({
        recipients: [
          SALON,
          makePhone({ id: 2, name: "Chambre", receives_alerts: false }),
          makePhone({ id: 3, name: "PC", receives_alerts: false }),
          makePhone({ id: 4, name: "Tablette", receives_alerts: false, subscription_valid: false }),
        ],
      }),
      {
        "PATCH /api/phones/2": recording(sent, "PATCH /api/phones/2", answer(2)),
        "PATCH /api/phones/3": recording(sent, "PATCH /api/phones/3", answer(3)),
      },
    );

    // WHEN the parent chooses all the devices
    await press(screen.getByRole("button", { name: "Tous les appareils" }));

    // THEN each valid device that did not receive the alerts is asked to, and no other is touched
    await waitFor(() => expect(sent).toHaveLength(2));
    expect([...sent].sort((a, b) => a.key.localeCompare(b.key))).toEqual([
      { key: "PATCH /api/phones/2", body: { receives_alerts: true } },
      { key: "PATCH /api/phones/3", body: { receives_alerts: true } },
    ]);
    // AND once it is over (the button is free again), nothing is wrong to report
    await waitFor(() => expect(screen.getByRole("button", { name: "Tous les appareils" })).toBeEnabled());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("all devices is greyed while it runs", async () => {
    // GIVEN a babyphone that takes its time to answer
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    await renderPhones(
      makeState({ recipients: [SALON, makePhone({ id: 2, name: "Chambre", receives_alerts: false })] }),
      {
        "PATCH /api/phones/2": async () => {
          await gate;
          return Response.json({ id: 2 });
        },
      },
    );

    // WHEN the parent chooses all the devices
    const all = screen.getByRole("button", { name: "Tous les appareils" });
    await press(all);

    // THEN the button and the switches are greyed until the babyphone answers
    expect(all).toBeDisabled();
    expect(switchOf("Salon")).toBeDisabled();
    await act(async () => {
      release();
      await gate;
    });
    await waitFor(() => expect(all).toBeEnabled());
    expect(switchOf("Salon")).toBeEnabled();
  });

  it("all devices says when a part of them could not be changed", async () => {
    // GIVEN three devices to turn on, and a babyphone that refuses one of them
    await renderPhones(
      makeState({
        recipients: [
          SALON,
          makePhone({ id: 2, name: "Chambre", receives_alerts: false }),
          makePhone({ id: 3, name: "PC", receives_alerts: false }),
          makePhone({ id: 4, name: "Tablette", receives_alerts: false }),
        ],
      }),
      {
        "PATCH /api/phones/2": { body: { id: 2 } },
        "PATCH /api/phones/3": { status: 404, body: { detail: "Not found.", code: "not_found" } },
        "PATCH /api/phones/4": { body: { id: 4 } },
      },
    );

    // WHEN the parent chooses all the devices
    await press(screen.getByRole("button", { name: "Tous les appareils" }));

    // THEN the screen says that two of the three went through, and why the other did not
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("2 appareils sur 3 ont été changés");
    expect(alert).toHaveTextContent("Introuvable : la liste a peut-être changé.");
  });

  it("all devices says it when none could be changed", async () => {
    // GIVEN a babyphone that does not answer
    await renderPhones(
      makeState({ recipients: [SALON, makePhone({ id: 2, name: "Chambre", receives_alerts: false })] }),
      {
        "PATCH /api/phones/2": () => Promise.reject(new TypeError("Failed to fetch")),
      },
    );

    // WHEN the parent chooses all the devices
    await press(screen.getByRole("button", { name: "Tous les appareils" }));

    // THEN the screen says that the babyphone does not answer
    expect(await screen.findByRole("alert")).toHaveTextContent("Le babyphone ne répond pas.");
  });

  it.each([
    ["every device already receives the alerts", [SALON, CHAMBRE], "Tous les appareils reçoivent déjà les alertes."],
    [
      "the others have an invalid subscription",
      [SALON, makePhone({ id: 2, name: "Chambre", receives_alerts: false, subscription_valid: false })],
      "Tous les appareils qui le peuvent reçoivent déjà les alertes.",
    ],
    ["no device can receive them", [], "Aucun appareil ne peut recevoir les alertes."],
  ])("all devices is greyed, with the reason, when %s", async (_case, recipients, reason) => {
    // GIVEN a babyphone with nothing to turn on
    await renderPhones(makeState({ recipients }));

    // THEN the button is greyed and says why
    const all = screen.getByRole("button", { name: "Tous les appareils" });
    expect(all).toBeDisabled();
    expect(all).toHaveAccessibleDescription(reason);
  });

  it("a refusal shows its text", async () => {
    // GIVEN a babyphone that refuses to stop the last recipient (the app's state was out of date)
    await renderPhones(makeState({ recipients: [SALON, CHAMBRE] }), {
      "PATCH /api/phones/2": LAST_RECIPIENT_REFUSAL,
    });

    // WHEN the parent turns the alerts of a device off
    await press(switchOf("Chambre"));

    // THEN the line of that device says why, with the text of the refusal
    expect(await within(rowOf("Chambre")).findByRole("alert")).toHaveTextContent(
      "C'est le dernier appareil qui reçoit les alertes : il les garde tant que le babyphone est en service.",
    );
    // AND the switches are free again
    expect(switchOf("Chambre")).toBeEnabled();
  });

  it("an unreachable babyphone is said", async () => {
    // GIVEN a babyphone that does not answer
    await renderPhones(makeState({ recipients: [SALON, CHAMBRE] }), {
      "PATCH /api/phones/2": () => Promise.reject(new TypeError("Failed to fetch")),
    });

    // WHEN the parent turns the alerts of a device off
    await press(switchOf("Chambre"));

    // THEN the screen says it
    expect(await within(rowOf("Chambre")).findByRole("alert")).toHaveTextContent("Le babyphone ne répond pas.");
  });

  it("a refusal of taking the alerts shows its text", async () => {
    // GIVEN this device is in the list, but the babyphone refuses when the request comes: it lost its notifications
    await renderPhones(
      makeState({ recipients: [SALON] }),
      {
        "POST /api/phones/take-alerts": { status: 409, body: { detail: "Refused.", code: "last_recipient" } },
      },
      1,
    );

    // WHEN the parent takes the alerts
    await press(screen.getByRole("button", { name: "Je prends les alertes" }));

    // THEN the screen says why
    expect(await screen.findByRole("alert")).toHaveTextContent("C'est le dernier appareil qui reçoit les alertes");
  });

  it("a new action starts clean: the failure of the previous one is gone", async () => {
    // GIVEN a failed change of a switch
    await renderPhones(
      makeState({ recipients: [SALON, CHAMBRE] }),
      {
        "PATCH /api/phones/2": LAST_RECIPIENT_REFUSAL,
        "POST /api/phones/take-alerts": { body: [] },
      },
      1,
    );
    await press(switchOf("Chambre"));
    expect(await screen.findByRole("alert")).toBeInTheDocument();

    // WHEN the parent takes the alerts instead
    await press(screen.getByRole("button", { name: "Je prends les alertes" }));

    // THEN the old failure is no longer shown
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("the list is greyed when the babyphone no longer answers", async () => {
    // GIVEN a stream that has been silent for a while
    streamIs({ status: "silent", lastMessageAt: Date.now() - 45_000, reachedSinceOpening: true });

    // WHEN the screen shows the last list it knows
    await renderPhones(makeState({ recipients: [SALON, CHAMBRE] }));

    // THEN the list is marked as out of date (greyed by the style), and still readable
    expect(screen.getByRole("group", { name: "Appareils du babyphone" })).toHaveAttribute("data-stale", "true");
    expect(switchOf("Salon")).toBeChecked();
  });

  it("the list is greyed while the babyphone is being reached again", async () => {
    // GIVEN a stream that waits for a message after the app came back to the front, with news from long ago
    streamIs({ status: "connecting", lastMessageAt: Date.now() - 90_000, reachedSinceOpening: true });

    // WHEN the screen shows the last list it knows
    await renderPhones(makeState({ recipients: [SALON, CHAMBRE] }));

    // THEN the list is marked as out of date
    expect(screen.getByRole("group", { name: "Appareils du babyphone" })).toHaveAttribute("data-stale", "true");
  });

  it("without a state yet, says that it is connecting, and offers nothing", async () => {
    // GIVEN no state in the cache and a babyphone that does not answer yet
    await renderPhones(null, { "GET /api/state": () => new Promise<Response>(() => {}) });

    // THEN the screen says it is connecting, with no list and no action
    expect(screen.getByText("Connexion au babyphone…")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Appareils du babyphone" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Je prends les alertes" })).not.toBeInTheDocument();
  });

  describe("the devices of the nest", () => {
    const PEOPLE = [
      { id: 1, name: "Parent A", is_admin: true },
      { id: 2, name: "Parent B", is_admin: false },
    ];
    const mine = makePhone({ id: 1, name: "Salon", person_id: 1 });
    const theirs = makePhone({ id: 2, name: "Chambre", person_id: 2 });
    const nest = (me: number) =>
      makeNest({ people: PEOPLE, phone_id: me, person_id: me === 1 ? 1 : 2, is_admin: me === 1 });
    const asMember = { "GET /api/nest": { body: nest(2) } };

    it("groups them by person, the one who calls first, with when each was seen", async () => {
      // GIVEN a member
      await renderPhones(makeState({ recipients: [mine, theirs] }), asMember, 2);

      // THEN
      const names = screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent);
      expect(names.slice(0, 2)).toEqual(["Parent B", "Parent A · super admin"]);
      expect(within(rowOf("Chambre")).getByText(/^Vu /)).toBeInTheDocument();
    });

    it("greys the last device of the super admin, with the reason", async () => {
      await renderPhones(makeState({ recipients: [mine, theirs] }), asMember, 2);

      const remove = screen.getByRole("button", { name: "Retirer Salon" });
      expect(remove).toBeDisabled();
      expect(remove).toHaveAccessibleDescription("Dernier appareil du super admin : il reste dans le nid.");
      expect(screen.getByRole("button", { name: "Retirer Chambre" })).toBeEnabled();
    });

    it("greys the last recipient in service, with the reason", async () => {
      await renderPhones(inService([{ ...mine, receives_alerts: false }, theirs]), asMember, 2);

      const remove = screen.getByRole("button", { name: "Retirer Chambre" });
      expect(remove).toBeDisabled();
      expect(remove).toHaveAccessibleDescription(LAST_RECIPIENT_REASON);
    });

    it("opens the confirmation and the invitation", async () => {
      await renderPhones(makeState({ recipients: [mine, theirs] }), asMember, 2);

      await press(screen.getByRole("button", { name: "Retirer Chambre" }));
      expect(screen.getByRole("dialog", { name: "Retirer « Chambre » ?" })).toBeInTheDocument();
      await press(screen.getByRole("button", { name: "Annuler" }));
      await press(screen.getByRole("button", { name: "Ajouter un appareil" }));
      expect(screen.getByRole("dialog", { name: "Ajouter un appareil" })).toBeInTheDocument();
    });

    it("reminds the super admin to change the code after the last device of a person", async () => {
      await renderPhones(makeState({ recipients: [mine, theirs] }), {
        "GET /api/nest": { body: nest(1) },
        "POST /api/phones/2/remove": { status: 204 },
      });
      // The removal has a `fetch` of its own, built on the one of the page.
      vi.stubGlobal("fetch", () => Promise.resolve(new Response(null, { status: 204 })));
      onTestFinished(() => {
        vi.unstubAllGlobals();
      });

      await press(screen.getByRole("button", { name: "Retirer Chambre" }));
      await press(screen.getByRole("button", { name: "Retirer" }));

      expect(await screen.findByText("Pense à changer le code de sécurité.")).toBeInTheDocument();
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      // AND the focus is on the title: the button that asked is leaving
      const title = screen.getByRole("heading", { level: 1, name: "Appareils" });
      expect(title).toHaveFocus();
      // AND the reminder is right under it: a phone that scrolls to the title shows it
      expect(title.nextElementSibling).toHaveTextContent("Pense à changer le code de sécurité.");
      // AND a screen reader says it with the title: a status that appears with its text is often not announced
      expect(title).toHaveAccessibleDescription("Pense à changer le code de sécurité.");
    });

    /** The screen of the device `me`, where the removal of « Chambre » is accepted. */
    async function removingChambre(me: number, recipients: PhoneOut[]) {
      await renderPhones(makeState({ recipients }), {
        "GET /api/nest": { body: nest(me) },
        "POST /api/phones/2/remove": { status: 204 },
      });
      vi.stubGlobal("fetch", () => Promise.resolve(new Response(null, { status: 204 })));
      onTestFinished(() => {
        vi.unstubAllGlobals();
      });
    }

    async function removeChambre(): Promise<void> {
      await press(screen.getByRole("button", { name: "Retirer Chambre" }));
      const code = screen.queryByLabelText("Code de sécurité");
      if (code !== null) {
        fireEvent.change(code, { target: { value: "code secret" } });
      }
      await press(screen.getByRole("button", { name: "Retirer" }));
      await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    }

    it("keeps the reminder when another removal is cancelled or an invitation opened", async () => {
      const other = makePhone({ id: 3, name: "PC", person_id: 1 });
      await removingChambre(1, [mine, theirs, other]);
      await removeChambre();

      await press(screen.getByRole("button", { name: "Retirer PC" }));
      await press(screen.getByRole("button", { name: "Annuler" }));
      await press(screen.getByRole("button", { name: "Ajouter un appareil" }));
      await press(screen.getByRole("button", { name: "Fermer" }));

      expect(screen.getByText("Pense à changer le code de sécurité.")).toBeInTheDocument();
    });

    it("keeps another removal window open when the answer comes after the alarm closed the first", async () => {
      // GIVEN a removal sent and not answered, in service
      const other = makePhone({ id: 3, name: "PC", person_id: 1 });
      await renderPhones(inService([mine, theirs, other]), { "GET /api/nest": { body: nest(1) } });
      let answer: (response: Response) => void = () => {};
      vi.stubGlobal("fetch", () => new Promise<Response>((resolve) => (answer = resolve)));
      onTestFinished(() => {
        vi.unstubAllGlobals();
      });
      await press(screen.getByRole("button", { name: "Retirer Chambre" }));
      await press(screen.getByRole("button", { name: "Retirer" }));
      // AND the alarm closed its window, then another one was opened
      ringAlarm(true);
      await press(screen.getByRole("button", { name: "Arrêter l'alarme" }));
      await press(screen.getByRole("button", { name: "Retirer PC" }));

      // WHEN the first answer arrives
      await act(async () => {
        answer(new Response(null, { status: 204 }));
        await new Promise((resolve) => setTimeout(resolve, 0));
      });

      // THEN
      expect(screen.getByRole("dialog", { name: "Retirer « PC » ?" })).toBeInTheDocument();
    });

    it("does not remind a member", async () => {
      const third = makePhone({ id: 3, name: "PC", person_id: 3 });
      await removingChambre(3, [mine, theirs, third]);

      await removeChambre();

      expect(screen.queryByText("Pense à changer le code de sécurité.")).not.toBeInTheDocument();
    });

    it("does not remind while that person has another device", async () => {
      const second = makePhone({ id: 3, name: "PC", person_id: 2 });
      await removingChambre(1, [mine, theirs, second]);

      await removeChambre();

      expect(screen.queryByText("Pense à changer le code de sécurité.")).not.toBeInTheDocument();
    });
  });
});
