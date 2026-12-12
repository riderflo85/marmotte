import { expect, test } from "@playwright/test";

import { makePhone, makeState } from "../src/test/stateFixture.ts";
import { expectLivePlaying, installFakeBabyphone, liveScreen } from "./fakeBabyphone.ts";

test("in service the app opens on the live", async ({ page }) => {
  // A Sieste is running: the parent who opens the app wants to see the baby, not the state.
  const fake = await installFakeBabyphone(page, {
    state: makeState({ mode: "sieste", service: "sieste", recipients: [makePhone()] }),
  });

  await page.goto("/");

  await expect(page).toHaveURL(/\/live$/);
  await expectLivePlaying(page);
  expect(fake.requests()).toContain("GET /api/state");
  expect(fake.requests().filter((request) => request.startsWith("POST /api/live/offer"))).not.toHaveLength(0);
});

test("an alert path opens the live", async ({ page }) => {
  // The notification of an alert opens `/live`, whatever the mode: here the babyphone is out of service, and the rule
  // "in service, go to the live" would not have sent the parent there. The app stays, and shows the baby.
  await installFakeBabyphone(page, { state: makeState({ recipients: [makePhone()] }) });

  await page.goto("/live");

  await expect(page).toHaveURL(/\/live$/);
  await expectLivePlaying(page);
  await expect(liveScreen(page).getByText("Mise en place")).toBeVisible();
});
