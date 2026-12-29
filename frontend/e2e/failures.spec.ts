import { expect, type Locator, test } from "@playwright/test";

import { makePhone, makeState } from "../src/test/stateFixture.ts";
import { expectLivePlaying, installFakeBabyphone, liveScreen } from "./fakeBabyphone.ts";

/** The box of an element on the screen. `boundingBox` does not retry: the element must be there for good. */
async function box(locator: Locator): Promise<{ x: number; y: number; width: number; height: number }> {
  await expect(locator).toBeVisible();
  // https://playwright.dev/docs/api/class-locator#locator-bounding-box
  const found = await locator.boundingBox();
  if (found === null) {
    throw new Error("The element has no box on the screen.");
  }
  return found;
}

test("a failed detection is followed until the restart", async ({ page }, testInfo) => {
  // The clock of Playwright, so that the silence of the restart passes at once.
  // https://playwright.dev/docs/clock
  await page.clock.install();
  const sieste = makeState({ mode: "sieste", service: "sieste", recipients: [makePhone()] });
  const fake = await installFakeBabyphone(page, { state: sieste });
  await page.goto("/");
  await expect(page).toHaveURL(/\/live$/);
  await expectLivePlaying(page);

  const live = liveScreen(page);
  const warning = live.getByRole("alert").filter({ hasText: "La détection est en panne." });
  const reboot = page.getByRole("button", { name: "Redémarrer le babyphone" });
  const goOn = page.getByText("Les alertes continuent.");
  const restarting = page.getByText("Le babyphone redémarre…");
  await expect(warning).toBeHidden();
  await expect(reboot).toBeHidden();

  fake.setState({ ...sieste, detection: { status: "failed", warning: "failed" }, reboot_allowed: true });
  await expect(warning).toBeVisible();
  // Once on the page: over the live on a phone, on the state next to the live on a wide screen.
  await expect(reboot).toHaveCount(1);
  const onPhone = testInfo.project.name === "iphone";
  const holder = onPhone ? live : page.getByRole("region", { name: "État du babyphone" });
  await expect(holder.getByRole("button", { name: "Redémarrer le babyphone" })).toBeVisible();
  await expect(goOn).toHaveCount(0);

  // Neither covers a control of the live, and what is over the image stays above its middle.
  const liveBox = await box(live);
  const middle = liveBox.y + liveBox.height / 2;
  const controls = [
    live.getByRole("button", { name: "Jour", exact: true }),
    live.getByRole("button", { name: "Nuit", exact: true }),
    live.getByRole("button", { name: /^Son :/ }),
  ];
  for (const shown of [await box(warning), await box(reboot)]) {
    for (const control of controls) {
      const other = await box(control);
      const apart =
        shown.x + shown.width <= other.x ||
        other.x + other.width <= shown.x ||
        shown.y + shown.height <= other.y ||
        other.y + other.height <= shown.y;
      expect(apart, "A control of the live is covered").toBe(true);
    }
  }
  for (const over of onPhone ? [warning, reboot] : [warning]) {
    const shown = await box(over);
    expect(shown.y + shown.height).toBeLessThanOrEqual(middle);
  }

  // The window says what comes back by itself, and nothing is asked before the parent confirms.
  await reboot.click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("La Sieste reprendra seule.");
  const asked = () => fake.requests().filter((request) => request.startsWith("POST /api/reboot"));
  expect(asked()).toHaveLength(0);
  await dialog.getByRole("button", { name: "Redémarrer", exact: true }).click();
  await expect(restarting).toBeVisible();
  await expect(reboot).toBeHidden();

  // The babyphone goes down: silent long enough to be said, too short for the alarm (2 min).
  fake.setSilent(true);
  await page.clock.runFor(25_000);
  await expect(page.getByText("Le babyphone ne répond pas.").first()).toBeVisible();
  await expect(restarting).toBeVisible();

  // It comes back and starts: the restart is over.
  fake.setState({
    ...sieste,
    mode: "starting",
    startup_remaining_s: 100,
    camera: { ...sieste.camera, status: "unknown" },
    mic: { ...sieste.mic, status: "unknown", level_db: null },
    detection: { status: "unknown", warning: "none" },
  });
  fake.setSilent(false);
  await page.clock.runFor(21_000);
  await expect(page.getByText("Le babyphone ne répond pas.")).toHaveCount(0);
  await expect(restarting).toBeHidden();
  await expect(reboot).toBeHidden();

  fake.setState(sieste);
  await expect(live.getByText("Sieste", { exact: true })).toBeVisible();
  await expect(restarting).toBeHidden();
  // The text itself, wherever and however it could stay: on the live in any look, or on the state next to it.
  await expect(page.getByText("La détection est en panne.")).toHaveCount(0);
  await expect(reboot).toBeHidden();
  await expect(goOn).toHaveCount(0);
  await expectLivePlaying(page);
  expect(asked()).toHaveLength(1);
});
