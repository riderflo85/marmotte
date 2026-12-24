import { expect, type Page, test } from "@playwright/test";

import { ALARM_MESSAGE } from "../src/connection/diagnosis.ts";
import { SHARE_TEXT } from "../src/device/share.ts";
import { makeNest, makePhone, makeState } from "../src/test/stateFixture.ts";
import { expectLivePlaying, INVITATION_CODE, installFakeBabyphone } from "./fakeBabyphone.ts";

const REMOVED = "Cet appareil n'est plus appairé";
const REMIND = "Pense à changer le code de sécurité.";

/**
 * In place of the vibration of the device (none on WebKit): what rings is kept, the cancellation (`0`) left out. The
 * message of the alarm is not enough to tell: a removed device does not show it, even while the alarm rings.
 * https://developer.mozilla.org/en-US/docs/Web/API/Navigator/vibrate
 */
async function recordAlarm(page: Page): Promise<() => Promise<VibratePattern[]>> {
  await page.addInitScript(() => {
    const rung: VibratePattern[] = [];
    Object.assign(window, { rung });
    Object.defineProperty(navigator, "vibrate", {
      value: (pattern: VibratePattern) => {
        if (pattern !== 0) {
          rung.push(pattern);
        }
        return true;
      },
    });
  });
  return () => page.evaluate(() => (window as unknown as { rung: VibratePattern[] }).rung);
}

/** A babyphone in service, watched on the live, with the clock of Playwright and the alarm recorded. */
async function watchSieste(page: Page) {
  await page.clock.install();
  const rung = await recordAlarm(page);
  const state = makeState({ mode: "sieste", service: "sieste", recipients: [makePhone()] });
  const fake = await installFakeBabyphone(page, { state });
  await page.goto("/");
  await expect(page).toHaveURL(/\/live$/);
  await expectLivePlaying(page);
  return { fake, rung };
}

/** A first launch in a tab of the browser, up to the pairing. */
async function openPairing(page: Page): Promise<void> {
  await page.goto("/");
  await page.getByRole("button", { name: "Continuer sans installer" }).click();
}

/** Fills the form that joins the nest, with `code` as the invitation code. */
async function fillJoin(page: Page, code: string): Promise<void> {
  await page.getByLabel("Nom du nid").fill("Test burrow");
  await page.getByLabel("Code de sécurité", { exact: true }).fill("code secret");
  await page.getByLabel("Code d'invitation").fill(code);
}

/** The device is in: the parent puts the notifications off, and is on the state. */
async function expectEntered(page: Page): Promise<void> {
  await expect(page.getByRole("heading", { name: "Les notifications" })).toBeVisible();
  await page.getByRole("button", { name: "Plus tard" }).click();
  await expect(page.getByRole("heading", { name: "Mise en place" })).toBeVisible();
}

test("creating the nest", async ({ page, browserName }) => {
  // An iPhone or an iPad creates the nest from the installed app only: Safari says so with `navigator.standalone`.
  if (browserName === "webkit") {
    await page.addInitScript(() => Object.defineProperty(navigator, "standalone", { value: true }));
  }
  const fake = await installFakeBabyphone(page, {
    state: makeState(),
    welcomeDone: false,
    paired: false,
    nestExists: false,
  });
  if (browserName === "webkit") {
    await page.goto("/");
  } else {
    await openPairing(page);
  }

  await page.getByLabel("Code de l'étiquette").fill("ABCDE-FGHJK");
  await page.getByLabel("Nom du nid").fill("Test burrow");
  await page.getByLabel("Code de sécurité", { exact: true }).fill("code secret");
  await page.getByLabel("Code de sécurité, encore une fois", { exact: true }).fill("code secret");
  await page.getByLabel("Ton prénom").fill("Parent A");
  await page.getByLabel("Nom de l'appareil").fill("Salon");
  await page.getByRole("button", { name: "Créer" }).click();
  await page.getByRole("button", { name: "J'ai noté le code" }).click();

  await expectEntered(page);
  expect(fake.requests()).toContain(
    'POST /api/pairing/nest {"label_code":"ABCDE-FGHJK","nest_name":"Test burrow","security_code":"code secret","person_name":"Parent A","device_name":"Salon"}',
  );
});

test("joining the nest", async ({ page }) => {
  const fake = await installFakeBabyphone(page, { state: makeState(), welcomeDone: false, paired: false });
  await openPairing(page);

  await fillJoin(page, INVITATION_CODE);
  await page.getByLabel("Nom de l'appareil").fill("Chambre");
  await page.getByRole("button", { name: "Rejoindre" }).click();

  await expectEntered(page);
  expect(fake.requests()).toContain(
    `POST /api/pairing/join {"nest_name":"Test burrow","security_code":"code secret","invitation_code":"${INVITATION_CODE}","device_name":"Chambre"}`,
  );
});

test("a wrong code keeps what was typed, then makes the device wait", async ({ page }) => {
  await page.clock.install();
  await installFakeBabyphone(page, { state: makeState(), welcomeDone: false, paired: false });
  await openPairing(page);
  const join = page.getByRole("button", { name: "Rejoindre" });
  const refused = page.getByText("Le nom, le code de sécurité ou le code d'invitation ne convient pas.");

  await fillJoin(page, "WRONG2");
  for (let attempt = 1; attempt <= 5; attempt += 1) {
    await join.click();
    await expect(refused).toBeVisible();
    await expect(join).toBeEnabled();
  }
  await expect(page.getByLabel("Nom du nid")).toHaveValue("Test burrow");
  await expect(page.getByLabel("Code de sécurité", { exact: true })).toHaveValue("code secret");
  await expect(page.getByLabel("Code d'invitation")).toHaveValue("WRONG2");

  await join.click();
  await expect(page.getByText("Trop d'essais.")).toBeVisible();
  await expect(page.getByText(/Nouvel essai possible dans (5 min|4 min \d+ s)/)).toBeVisible();
  await expect(join).toBeDisabled();

  await page.clock.runFor(301_000);
  await page.getByLabel("Code d'invitation").fill(INVITATION_CODE);
  await join.click();
  await expectEntered(page);
});

test("a device removed during the live says so, and rings no alarm", async ({ page }) => {
  const { fake, rung } = await watchSieste(page);

  fake.removeThisDevice();
  await expect(page.getByRole("heading", { name: REMOVED })).toBeVisible();

  // Longer than the silence that rings in service (2 min).
  await page.clock.runFor(180_000);
  expect(await rung()).toEqual([]);
  await expect(page.getByRole("heading", { name: REMOVED })).toBeVisible();
  await expect(page.locator("video")).toHaveCount(0);
});

// The control of the journey above: in the same setting, a cut does ring, and the record sees it.
test("a network cut during the live rings the alarm", async ({ page }) => {
  const { fake, rung } = await watchSieste(page);

  fake.setSilent(true);
  await page.clock.runFor(180_000);

  await expect(page.getByText(ALARM_MESSAGE)).toBeVisible();
  expect((await rung()).length).toBeGreaterThan(0);
});

/** The devices screen of a babyphone in service, with the clock of Playwright. */
async function phonesInSieste(page: Page) {
  await page.clock.install();
  const state = makeState({
    mode: "sieste",
    service: "sieste",
    recipients: [makePhone(), makePhone({ id: 2, name: "Tablette" })],
  });
  const fake = await installFakeBabyphone(page, { state });
  // In service the app opens on the live.
  await page.goto("/");
  await expect(page).toHaveURL(/\/live$/);
  await page.getByRole("link", { name: "Appareils" }).click();
  await expect(page.getByRole("button", { name: "Retirer Tablette" })).toBeEnabled();
  return fake;
}

/** The alarm rings: no window is left over it, and it stops at a tap. None comes back afterwards. */
async function expectAlarmStoppable(page: Page): Promise<void> {
  await expect(page.getByText(ALARM_MESSAGE)).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByRole("button", { name: "Arrêter l'alarme" }).click();
  await expect(page.getByText(ALARM_MESSAGE)).toHaveCount(0);
  await expect(page.getByRole("dialog")).toHaveCount(0);
}

test("the alarm can be stopped with an invitation open", async ({ page }) => {
  const fake = await phonesInSieste(page);
  await page.getByRole("button", { name: "Ajouter un appareil" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();

  fake.setSilent(true);
  await page.clock.runFor(180_000);

  await expectAlarmStoppable(page);
});

test("the alarm can be stopped with a removal in flight", async ({ page }) => {
  const fake = await phonesInSieste(page);
  await page.getByRole("button", { name: "Retirer Tablette" }).click();

  fake.setSilent(true);
  await page.clock.runFor(100_000);
  await page.getByRole("dialog").getByRole("button", { name: "Retirer" }).click();
  await expect(page.getByText("Envoi au babyphone…")).toBeVisible();
  await page.clock.runFor(30_000);

  await expectAlarmStoppable(page);
});

test("a tab of an iPhone or an iPad does not create the nest", async ({ page, browserName }) => {
  test.skip(browserName !== "webkit", "A computer creates the nest from its browser.");
  await installFakeBabyphone(page, { state: makeState(), welcomeDone: false, paired: false, nestExists: false });
  await openPairing(page);

  await expect(page.getByRole("heading", { name: "Installe d'abord Marmotte sur cet appareil" })).toBeVisible();
  await expect(page.getByLabel("Code de l'étiquette")).toHaveCount(0);
});

test("inviting a device: QR code, code, share of the link, then it joins", async ({ page }) => {
  // In place of the share sheet of the device, which a journey cannot open: what was shared is kept.
  // https://developer.mozilla.org/en-US/docs/Web/API/Navigator/share
  await page.addInitScript(() => {
    const shared: ShareData[] = [];
    Object.assign(window, { shared });
    Object.defineProperty(navigator, "share", { value: async (data: ShareData) => void shared.push(data) });
    // The link only: no choice between the link and the image.
    Object.defineProperty(navigator, "canShare", { value: () => false });
  });
  const mine = makePhone({ name: "Salon" });
  const fake = await installFakeBabyphone(page, { state: makeState({ recipients: [mine] }) });
  await page.goto("/phones");

  await page.getByRole("button", { name: "Ajouter un appareil" }).click();
  await page.getByLabel("Parent A").check();
  await page.getByLabel("C'est un appareil en plus").check();
  await page.getByRole("button", { name: "Afficher le code" }).click();

  await expect(page.getByRole("img", { name: "QR code de l'adresse de Marmotte" })).toBeVisible();
  await expect(page.getByText("ABC 234")).toBeVisible();
  // One more device: a `replaces_id` would remove one of the nest.
  expect(fake.requests()).toContain('POST /api/nest/invitations {"person_id":1}');
  await page.getByRole("button", { name: "Partager" }).click();
  // The address and a sentence, never the code.
  const url = new URL(page.url()).origin;
  await expect
    .poll(() => page.evaluate(() => (window as unknown as { shared: ShareData[] }).shared))
    .toEqual([{ text: SHARE_TEXT, url }]);

  fake.setState(makeState({ recipients: [mine, makePhone({ id: 2, name: "Chambre" })] }));
  await expect(page.getByRole("heading", { name: "Chambre a rejoint le nid" })).toBeVisible();
});

test("removing the last device of a person, at the end of a long list", async ({ page }) => {
  // The size of an iPhone on every profile: the list must be longer than the screen.
  await page.setViewportSize({ width: 393, height: 659 });
  const nest = makeNest({
    people: [
      { id: 1, name: "Parent A", is_admin: true },
      { id: 2, name: "Parent B", is_admin: false },
    ],
  });
  const recipients = [
    ...[1, 2, 3, 4, 5].map((id) => makePhone({ id, name: `Appareil ${id}` })),
    makePhone({ id: 6, name: "Tablette", person_id: 2 }),
  ];
  const fake = await installFakeBabyphone(page, { state: makeState({ recipients }), nest });
  await page.goto("/phones");

  await page.getByRole("button", { name: "Retirer Tablette" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Retirer" }).click();

  await expect(page.getByRole("button", { name: "Retirer Tablette" })).toHaveCount(0);
  await expect(page.getByRole("heading", { level: 1, name: "Appareils" })).toBeFocused();
  // Seen without scrolling.
  // https://playwright.dev/docs/api/class-locatorassertions#locator-assertions-to-be-in-viewport
  await expect(page.getByText(REMIND)).toBeInViewport({ ratio: 1 });
  expect(fake.requests()).toContain("POST /api/phones/6/remove {}");
});
