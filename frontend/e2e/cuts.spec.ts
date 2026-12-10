import { expect, test } from "@playwright/test";

import { makePhone, makeState } from "../src/test/stateFixture.ts";
import { installFakeBabyphone } from "./fakeBabyphone.ts";

const DEVICE_OFFLINE = "Cet appareil n'a plus de réseau.";
const BABYPHONE_SILENT = "Le babyphone ne répond pas.";

/**
 * How long the clock of the page may run on by itself, after a `runFor`, before a message must be there: the clock goes on
 * with real time between two `runFor`, and a message that comes late must not be waited for until it comes.
 */
const AFTER_CLOCK = { timeout: 4_000 };

test("offline device shows its message", async ({ page, context }) => {
  await installFakeBabyphone(page, { state: makeState({ recipients: [makePhone()] }) });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Mise en place" })).toBeVisible();
  await expect(page.getByText(DEVICE_OFFLINE)).toBeHidden();

  // The device loses its network (the Wi-Fi of the phone is off): the message names this device.
  // https://playwright.dev/docs/api/class-browsercontext#browser-context-set-offline
  await context.setOffline(true);
  await expect(page.getByText(DEVICE_OFFLINE)).toBeVisible();

  // The network is back: the message goes away by itself.
  await context.setOffline(false);
  await expect(page.getByText(DEVICE_OFFLINE)).toBeHidden();
});

test("a silent babyphone is shown within 30 s", async ({ page }) => {
  // The clock of Playwright, installed before the page loads: `runFor` makes the app's seconds pass at once, timers
  // included, so that nothing waits for real.
  // https://playwright.dev/docs/clock
  // https://playwright.dev/docs/api/class-clock#clock-run-for
  await page.clock.install();
  const fake = await installFakeBabyphone(page, { state: makeState({ recipients: [makePhone()] }) });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Mise en place" })).toBeVisible();
  await expect(page.getByText(BABYPHONE_SILENT)).toBeHidden();

  // The babyphone stops answering (unplugged, out of the Wi-Fi). The stream waits 20 s before it says so.
  fake.setSilent(true);
  await page.clock.runFor(10_000);
  await expect(page.getByText(BABYPHONE_SILENT)).toBeHidden();
  await page.clock.runFor(15_000);
  await expect(page.getByText(BABYPHONE_SILENT)).toBeVisible(AFTER_CLOCK);
  // The last state stays on the screen, with the age of the last news, instead of a screen that looks alive.
  await expect(page.getByText(/Dernière nouvelle il y a \d+ s/)).toBeVisible();

  // The babyphone is back: the stream opens a new connection at its next check, and the message goes away.
  fake.setSilent(false);
  await page.clock.runFor(21_000);
  await expect(page.getByText(BABYPHONE_SILENT)).toBeHidden();
});

test("opened far from home shows the message without black screen", async ({ page }) => {
  // The parent is on 4G and the babyphone is out of reach: every request of the app stays unanswered.
  await page.clock.install();
  await installFakeBabyphone(page, { state: makeState({ recipients: [makePhone()] }), silent: true });
  await page.goto("/");

  // At once there is a screen, with its header and its navigation, and it says that the app is connecting.
  await expect(page.getByText("Marmotte", { exact: true })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Navigation principale" })).toBeVisible();
  await expect(page.getByText("Connexion au babyphone…")).toBeVisible();

  // Then it says why nothing comes.
  await page.clock.runFor(25_000);
  await expect(page.getByText(BABYPHONE_SILENT)).toBeVisible(AFTER_CLOCK);
  await expect(page.getByText("L'état du babyphone n'est pas connu.")).toBeVisible(AFTER_CLOCK);

  // The live shows the same message over its image, not a black screen with nothing to say.
  await page.getByRole("link", { name: "Live" }).click();
  await expect(page).toHaveURL(/\/live$/);
  await expect(page.getByText(BABYPHONE_SILENT)).toBeVisible();
  await expect(page.getByText("Connexion au live…")).toBeVisible();
  await expect(page.locator("video")).toBeVisible();
});
