import { expect, test } from "@playwright/test";

import { makePhone, makeState } from "../src/test/stateFixture.ts";
import { expectLivePlaying, installFakeBabyphone, liveScreen } from "./fakeBabyphone.ts";

test("setup to the sieste opens the live", async ({ page }) => {
  // The babyphone is in the setup, with a device that receives the alerts: the Sieste can be launched.
  const recipients = [makePhone({ name: "Téléphone de test" })];
  const fake = await installFakeBabyphone(page, { state: makeState({ recipients }) });

  await page.goto("/");
  await expect(page).toHaveURL(/\/$/);
  await page.getByRole("link", { name: "Mise en place" }).click();

  // 1. The framing: the live, to point the camera.
  await expect(page.getByRole("heading", { name: "Cadrage" })).toBeVisible();
  await expectLivePlaying(page);
  await page.getByRole("button", { name: "Suivant" }).click();

  // 2. The micro test: the babyphone listens for 5 s, then says that the micro heard the noise.
  await expect(page.getByRole("heading", { name: "Test du micro" })).toBeVisible();
  await page.getByRole("button", { name: "Lancer le test" }).click();
  await expect(page.getByText("Fais du bruit : parle, tape dans tes mains…")).toBeVisible();
  fake.setState(makeState({ recipients, mic_test: { state: "passed", remaining_s: null } }));
  await expect(page.getByText("Le micro t'a entendu")).toBeVisible();
  await page.getByRole("button", { name: "Suivant" }).click();

  // 3. The mode: the countdown that the setting gives is in the field, the parent shortens it and launches the Sieste.
  await expect(page.getByRole("heading", { name: "Choix du mode" })).toBeVisible();
  const countdown = page.getByLabel("Durée du compte à rebours (en secondes)");
  await expect(countdown).toHaveValue("45");
  await countdown.fill("30");
  await page.getByRole("button", { name: "Lancer la Sieste" }).click();

  // The babyphone got the countdown, and the app is on the live, with the mode of the babyphone over the image.
  await expect.poll(() => fake.requests()).toContain('POST /api/modes/sieste {"countdown_s":30}');
  await expect(page).toHaveURL(/\/live$/);
  await expectLivePlaying(page);
  await expect(liveScreen(page).getByText(/Sieste dans \d+ s/)).toBeVisible();
});
