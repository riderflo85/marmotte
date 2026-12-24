import { expect, test } from "@playwright/test";

import { DEVICE_NAME_KEY, WELCOME_DONE_KEY } from "../src/device/identity.ts";
import { makeState } from "../src/test/stateFixture.ts";
import { installFakeBabyphone } from "./fakeBabyphone.ts";

/** What the first launch proposes as the name of a device, by profile (`defaultDeviceName`). */
const PROPOSED_NAME: Record<string, string> = { iphone: "iPhone", ipad: "iPad", desktop: "PC" };

test("iPhone not installed: guide, join the nest, later, then the state", async ({ page, browserName }, testInfo) => {
  // The iPhone and the iPad (WebKit) open Marmotte in Safari, not from its icon: they get the guide of the installation.
  test.skip(browserName !== "webkit", "The guide of the installation is for an iPhone or an iPad in Safari.");
  await installFakeBabyphone(page, { state: makeState(), welcomeDone: false, unpaired: { nestExists: true } });

  // The first launch comes before everything: the app opens on `/`, and goes to the welcome.
  await page.goto("/");
  await expect(page).toHaveURL(/\/welcome$/);
  await expect(page.getByText("Étape 1 sur 3")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Installer Marmotte" })).toBeVisible();
  await expect(page.getByText("Choisis « Sur l'écran d'accueil ».")).toBeVisible();
  await page.getByRole("button", { name: "Continuer sans installer" }).click();

  // The name is proposed from the kind of device, and the parent chooses another.
  await expect(page.getByRole("heading", { name: "Rejoindre le nid" })).toBeVisible();
  await expect(page.getByText("sera à appairer à part")).toBeVisible();
  const name = page.getByLabel("Nom de l'appareil");
  await expect(name).toHaveValue(PROPOSED_NAME[testInfo.project.name]);
  await page.getByLabel("Nom du nid").fill("Test burrow");
  await page.getByLabel("Code de sécurité", { exact: true }).fill("code secret");
  await page.getByLabel("Code d'invitation").fill("ABC234");
  await name.fill("Téléphone de test");
  await page.getByRole("button", { name: "Rejoindre" }).click();

  // Safari in a tab has no notifications: the step says what to do, and the parent puts it off.
  await expect(page.getByRole("heading", { name: "Les notifications" })).toBeVisible();
  await expect(page.getByText("installe d'abord Marmotte sur l'écran d'accueil")).toBeVisible();
  await page.getByRole("button", { name: "Plus tard" }).click();

  // The babyphone is not in service: the first launch ends on the state.
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { name: "Mise en place" })).toBeVisible();
  expect(await page.evaluate((key) => window.localStorage.getItem(key), WELCOME_DONE_KEY)).toBe("true");
  expect(await page.evaluate((key) => window.localStorage.getItem(key), DEVICE_NAME_KEY)).toBe("Téléphone de test");
});

test("computer: install hint, create the nest, later, then the state", async ({ page, browserName }) => {
  test.skip(browserName === "webkit", "An iPhone or an iPad has its own guide (the test above).");
  await installFakeBabyphone(page, { state: makeState(), welcomeDone: false, unpaired: { nestExists: false } });

  await page.goto("/");
  await expect(page).toHaveURL(/\/welcome$/);
  // No guide of Safari: the browser's own menu installs the app, and the parent goes on without.
  await expect(page.getByText("Marmotte s'installe comme une app")).toBeVisible();
  await page.getByRole("button", { name: "Continuer sans installer" }).click();

  await expect(page.getByLabel("Nom de l'appareil")).toHaveValue(PROPOSED_NAME.desktop);
  await page.getByLabel("Code de l'étiquette").fill("ABCDE-FGHJK");
  await page.getByLabel("Nom du nid").fill("Test burrow");
  await page.getByLabel("Code de sécurité", { exact: true }).fill("code secret");
  await page.getByLabel("Code de sécurité, encore une fois", { exact: true }).fill("code secret");
  await page.getByLabel("Ton prénom").fill("Parent A");
  await page.getByRole("button", { name: "Créer" }).click();
  await page.getByRole("button", { name: "J'ai noté le code" }).click();

  // The page reloads (on iOS, touching a notification opens the address of the app itself): the opening sends it back to
  // the welcome, which resumes at the notifications instead of pairing again.
  // https://playwright.dev/docs/api/class-page#page-reload
  await expect(page.getByRole("heading", { name: "Les notifications" })).toBeVisible();
  await page.reload();
  await expect(page).toHaveURL(/\/welcome$/);
  await expect(page.getByRole("heading", { name: "Les notifications" })).toBeVisible();
  await expect(page.getByLabel("Nom de l'appareil")).toHaveCount(0);

  // Whatever the browser says of the notifications (a headless one refuses them), the parent can put them off.
  await page.getByRole("button", { name: "Plus tard" }).click();

  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { name: "Mise en place" })).toBeVisible();
});
