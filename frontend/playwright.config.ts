import { defineConfig, devices } from "@playwright/test";

/** The port of the server that serves the built app (`npm run preview`) to the journeys. */
const PORT = 4173;

// The journeys of the main screens run on the built app (`npm run build` first), with the babyphone and its live faked in
// the page (`e2e/fakeBabyphone.ts`), on three profiles: an iPhone and an iPad (WebKit, the engine of Safari) and a PC
// (Chromium). The real live and the real notifications are tried on the devices (`docs/runbooks/tester-l-app.md`).
// https://playwright.dev/docs/test-configuration
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  // A test left with `.only` must not let the CI pass with the others skipped.
  forbidOnly: Boolean(process.env.CI),
  // One more try in the CI, kept apart in the report as "flaky": a browser that fails to start is not a regression of the app.
  retries: process.env.CI ? 1 : 0,
  // The report is uploaded by the CI when a journey fails.
  // https://playwright.dev/docs/test-reporters
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  expect: { timeout: 10_000 },
  use: {
    baseURL: `http://localhost:${PORT}`,
    // The service worker of the app would serve the pages and the files itself, out of reach of `page.route`, which
    // answers in place of the babyphone: it is blocked here, and tried on the devices.
    // https://playwright.dev/docs/api/class-testoptions#test-options-service-workers
    serviceWorkers: "block",
    trace: "on-first-retry",
  },
  // The server of the built app: Playwright starts it, waits for its port, and stops it. It never reuses a server that
  // already runs (`reuseExistingServer: false`): that could be an `npm run preview` started by hand, whose proxy sends
  // `/api` to the real web service. A busy port stops the run at once, with a message that says so: stop that server.
  // `MARMOTTE_E2E`: `vite.config.ts` then turns the `/api` proxy of the preview off, so that no request of a journey, even
  // one still in flight at the end of a test, reaches a real back-end. `env` and not a prefix of the command: it works
  // on every system.
  // https://playwright.dev/docs/test-webserver
  webServer: {
    command: `npm run preview -- --port ${PORT} --strictPort`,
    port: PORT,
    env: { MARMOTTE_E2E: "1" },
    reuseExistingServer: false,
  },
  // One project per profile: the device sets the browser engine, the viewport, the touch screen and the identifier of the
  // browser (which the first launch reads to tell an iPhone from a PC). `Desktop Chrome` is a window of 1280 x 720, `iPad
  // Pro 11 landscape` a screen of 1194 x 834: both are wide enough for the state and the live side by side.
  // https://playwright.dev/docs/test-projects
  // https://playwright.dev/docs/emulation#devices
  projects: [
    { name: "iphone", use: { ...devices["iPhone 15"] } },
    { name: "ipad", use: { ...devices["iPad Pro 11 landscape"] } },
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
  ],
});
