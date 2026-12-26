import { expect, type Page, test } from "@playwright/test";

import { joinFailureText, joiningText } from "../src/network/joinTexts.ts";
import { PAGE_POLL_MS } from "../src/network/poll.ts";
import { makeState } from "../src/test/stateFixture.ts";
import { type FakeBabyphone, installFakeBabyphone, SETUP_WIFI } from "./fakeBabyphone.ts";

/** The setup page as a phone on the Wi-Fi of the babyphone sees it, with the clock of Playwright. */
async function openSetupPage(page: Page): Promise<FakeBabyphone> {
  await page.clock.install();
  const fake = await installFakeBabyphone(page, { state: makeState(), setupWifi: SETUP_WIFI });
  await page.goto("/wifi.html");
  await expect(page.getByRole("heading", { level: 1, name: "Choisis le Wi-Fi du lieu" })).toBeVisible();
  return fake;
}

const joins = (fake: FakeBabyphone): string[] =>
  fake.requests().filter((request) => request.startsWith("POST /api/setup-wifi/join"));

test("choosing a saved network says that the babyphone leaves", async ({ page }) => {
  const fake = await openSetupPage(page);

  await page.getByRole("button", { name: /^Maison/ }).click();

  await expect(page.getByText(joiningText("Maison"))).toBeVisible();
  await expect(page.getByRole("button", { name: /^Livebox-1234/ })).toHaveCount(0);
  // Readings made during the attempt: nothing says that it is over. Two of them, the first one rendered by then.
  await page.clock.runFor(PAGE_POLL_MS);
  await page.clock.runFor(PAGE_POLL_MS);
  await expect(page.getByRole("button", { name: "Choisir un autre réseau" })).toHaveCount(0);
  expect(joins(fake)).toEqual(['POST /api/setup-wifi/join {"ssid":"Maison"}']);
});

test("a refused password is asked again, then the right one leaves", async ({ page }) => {
  const fake = await openSetupPage(page);
  const password = page.getByLabel("Mot de passe", { exact: true });
  const join = page.getByRole("button", { name: "Rejoindre" });

  await page.getByRole("button", { name: /^Livebox-1234/ }).click();
  await password.fill("mauvais mot de passe");
  await join.click();
  await expect(page.getByText(joiningText("Livebox-1234"))).toBeVisible();

  // The babyphone is back on its Wi-Fi, and says why at the next reading of the page.
  const failure = { ssid: "Livebox-1234", reason: "wrong_password" } as const;
  fake.setSetupWifi({ ...SETUP_WIFI, last_failure: failure });
  await page.clock.runFor(PAGE_POLL_MS);
  await expect(page.getByRole("alert")).toHaveText(joinFailureText(failure));
  await expect(password).toBeFocused();
  await expect(password).toHaveValue("");

  await password.fill("bon mot de passe");
  await join.click();
  await expect(page.getByText(joiningText("Livebox-1234"))).toBeVisible();
  // The old failure does not come back with the next readings.
  await page.clock.runFor(2 * PAGE_POLL_MS);
  await expect(page.getByText(joiningText("Livebox-1234"))).toBeVisible();
  expect(joins(fake)).toEqual([
    'POST /api/setup-wifi/join {"ssid":"Livebox-1234","password":"mauvais mot de passe"}',
    'POST /api/setup-wifi/join {"ssid":"Livebox-1234","password":"bon mot de passe"}',
  ]);
});

test("a hidden network is typed in « Autre réseau… »", async ({ page }) => {
  const fake = await openSetupPage(page);

  await page.getByRole("button", { name: "Autre réseau…" }).click();
  await page.getByLabel("Nom du réseau").fill("Voisins");
  await page.getByLabel("Mot de passe", { exact: true }).fill("mot de passe caché");
  await page.getByRole("button", { name: "Rejoindre" }).click();

  await expect(page.getByText(joiningText("Voisins"))).toBeVisible();
  expect(joins(fake)).toEqual([
    'POST /api/setup-wifi/join {"ssid":"Voisins","password":"mot de passe caché","hidden":true}',
  ]);
});
