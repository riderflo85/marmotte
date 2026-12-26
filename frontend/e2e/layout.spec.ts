import { expect, test } from "@playwright/test";

import { makePhone, makeState } from "../src/test/stateFixture.ts";
import { expectLivePlaying, installFakeBabyphone } from "./fakeBabyphone.ts";

test("a long name without spaces stays in its card on a narrow phone", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  const name = "W".repeat(40);
  await installFakeBabyphone(page, { state: makeState({ recipients: [makePhone({ name })] }) });
  await page.goto("/phones");

  // The list comes with the state, then is drawn again by person once the nest is read: a card measured before that may
  // leave the page in the middle of the measure, and has no box.
  await expect(page.getByRole("heading", { name: "Parent A" })).toBeVisible();
  const shown = page.getByText(name, { exact: true });
  await expect(shown).toBeVisible();
  const card = await page.getByRole("listitem").filter({ has: shown }).boundingBox();
  const text = await shown.boundingBox();
  if (card === null || text === null) {
    throw new Error("The device has no box on the screen.");
  }
  expect(text.x + text.width).toBeLessThanOrEqual(card.x + card.width);
  expect(card.x + card.width).toBeLessThanOrEqual(320);
});

test("state and live side by side", async ({ page }, testInfo) => {
  // A tablet and a PC are wide enough (900 x 600 px at least); a phone shows the state or the live, never both.
  test.skip(testInfo.project.name === "iphone", "A phone is not wide enough for two panes.");
  await installFakeBabyphone(page, {
    state: makeState({ mode: "sieste", service: "sieste", recipients: [makePhone()] }),
  });

  // In service the app opens on the live, and the state is beside it.
  await page.goto("/");
  await expect(page).toHaveURL(/\/live$/);
  await expectLivePlaying(page);

  const live = page.getByRole("region", { name: "Live" });
  const state = page.getByRole("region", { name: "État du babyphone" });
  await expect(live).toBeVisible();
  await expect(state).toBeVisible();
  await expect(state.getByRole("heading", { name: "Sieste" })).toBeVisible();

  // Side by side: the live on the left, the state on the right, on the same rows, with no overlap.
  const liveBox = await live.boundingBox();
  const stateBox = await state.boundingBox();
  if (liveBox === null || stateBox === null) {
    throw new Error("A pane has no box on the screen.");
  }
  expect(liveBox.x + liveBox.width).toBeLessThanOrEqual(stateBox.x);
  expect(Math.max(liveBox.y, stateBox.y)).toBeLessThan(
    Math.min(liveBox.y + liveBox.height, stateBox.y + stateBox.height),
  );

  // From the nav bar, `/` has the same two panes: in service the live goes on running beside the state.
  await page.getByRole("link", { name: "État" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(live).toBeVisible();
  await expect(state).toBeVisible();
});
