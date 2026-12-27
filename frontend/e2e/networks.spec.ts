import { expect, test } from "@playwright/test";

import { refusalText } from "../src/api/refusals.ts";
import { joiningText } from "../src/network/joinTexts.ts";
import { PAGE_POLL_MS } from "../src/network/poll.ts";
import { makeNetworks, makeState } from "../src/test/stateFixture.ts";
import { installFakeBabyphone, SETUP_WIFI } from "./fakeBabyphone.ts";

const HOME = { id: "Maison", ssid: "Maison", in_use: true };

test("a network added away from the setup Wi-Fi is saved for later", async ({ page }) => {
  const fake = await installFakeBabyphone(page, { state: makeState() });
  await page.goto("/settings");
  await expect(page.getByText("Aucun Wi-Fi enregistré.")).toBeVisible();

  await page.getByRole("button", { name: "Ajouter un réseau" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: /^Livebox-1234/ }).click();
  await dialog.getByLabel("Mot de passe", { exact: true }).fill("mot de passe");
  await dialog.getByRole("button", { name: "Enregistrer" }).click();

  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("Enregistré. Un mot de passe faux ne se verra que sur place.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Supprimer Livebox-1234" })).toBeVisible();
  // It searched as the window opened.
  expect(fake.requests()).toContain("POST /api/networks/scan");
  expect(fake.requests()).toContain('POST /api/networks {"ssid":"Livebox-1234","password":"mot de passe"}');
});

test("a saved network is removed, never the one in use", async ({ page }) => {
  const networks = makeNetworks({ saved: [HOME, { id: "Voisins", ssid: "Voisins", in_use: false }] });
  const fake = await installFakeBabyphone(page, { state: makeState(), networks });
  await page.goto("/settings");
  await expect(page.getByRole("button", { name: "Supprimer Voisins" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Supprimer Maison" })).toHaveCount(0);

  await page.getByRole("button", { name: "Supprimer Voisins" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Supprimer" }).click();

  await expect(page.getByText("Voisins")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Réseaux du babyphone" })).toBeFocused();
  expect(fake.requests()).toContain("POST /api/networks/Voisins/remove");
});

test("on the setup Wi-Fi, no Sieste until a network is chosen from the banner", async ({ page }) => {
  await page.clock.install();
  const network = { status: "failed", link: "setup", ssid: null, band: null } as const;
  const state = makeState({ network, sieste_blocked_by: ["setup_network"] });
  const fake = await installFakeBabyphone(page, { state, setupWifi: SETUP_WIFI });
  await page.goto("/");
  const banner = page.getByRole("status").filter({ hasText: refusalText("setup_network") });
  await expect(banner).toBeVisible();

  await page.getByRole("link", { name: "Mise en place" }).click();
  await page.getByRole("button", { name: "Passer" }).click();
  const sieste = page.getByRole("button", { name: "Lancer la Sieste" });
  await expect(sieste).toBeDisabled();
  await expect(sieste).toHaveAccessibleDescription(refusalText("setup_network"));

  await banner.getByRole("link", { name: "Choisir un réseau" }).click();
  await expect(page).toHaveURL(/\/settings#networks$/);
  await expect(page.getByRole("heading", { name: "Réseaux du babyphone" })).toBeInViewport();

  await page.getByRole("button", { name: "Ajouter un réseau" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: /^Maison/ }).click();
  await dialog.getByLabel("Mot de passe", { exact: true }).fill("mot de passe");
  await dialog.getByRole("button", { name: "Rejoindre" }).click();
  await expect(page.getByText(joiningText("Maison"))).toBeVisible();
  // The dialog searched as it opened: the babyphone searches without closing its Wi-Fi.
  expect(fake.requests()).toContain("POST /api/networks/scan");

  // The babyphone is on the network: the stream says it, the list is read again.
  fake.setState(makeState({ network: { status: "ok", link: "wifi", ssid: "Maison", band: "5" } }));
  fake.setSetupWifi(undefined);
  fake.setNetworks(makeNetworks({ saved: [HOME] }));
  await page.clock.runFor(PAGE_POLL_MS);
  await expect(banner).toHaveCount(0);
  await expect(page.getByText(joiningText("Maison"))).toHaveCount(0);
  await expect(page.getByText("connecté · 5 GHz")).toBeVisible();
});

test("a device that is not paired chooses the Wi-Fi before the pairing", async ({ page }) => {
  const fake = await installFakeBabyphone(page, {
    state: makeState(),
    welcomeDone: false,
    paired: false,
    setupWifi: SETUP_WIFI,
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Continuer sans installer" }).click();

  await expect(page.getByRole("heading", { name: "Choisis d'abord le Wi-Fi du lieu" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Choisir le Wi-Fi" })).toHaveAttribute("href", "http://10.42.0.1/");
  await expect(page.getByLabel("Nom du nid")).toHaveCount(0);

  fake.setSetupWifi(undefined);
  await page.getByRole("button", { name: "Réessayer" }).click();
  await expect(page.getByRole("heading", { name: "Rejoindre le nid" })).toBeVisible();
});
