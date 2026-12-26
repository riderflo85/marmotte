import { tanstackRouter } from "@tanstack/router-plugin/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { VitePWA } from "vite-plugin-pwa";
import { configDefaults } from "vitest/config";

// The colours of the manifest are those of `src/styles/variables.css` (light palette): the manifest is a JSON file and
// cannot read a CSS variable. `--color-background` is the background of the app, the one of its splash screen.
const BACKGROUND_COLOR = "#f7f5f2";

// The `Content-Security-Policy` of the pages and files of the app: the one that nginx sends in production
// (`system/nginx/nginx.conf`, where a test compares the two), given to `npm run preview` so that the Playwright journeys
// run under it, WebKit included. The app asks for nothing outside its own origin, and has no inline script or style.
// https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy
const CONTENT_SECURITY_POLICY =
  "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'";

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    // File-based routes: the plugin writes `src/routeTree.gen.ts` from `src/routes/`, and splits each route's
    // component into its own chunk. It goes before the React plugin, as the docs ask. The tests next to the routes
    // (`*.test.tsx`) are not routes.
    // https://tanstack.com/router/latest/docs/framework/react/installation/with-vite
    // https://tanstack.com/router/latest/docs/framework/react/guide/code-splitting
    // https://tanstack.com/router/latest/docs/framework/react/routing/file-naming-conventions
    tanstackRouter({ target: "react", autoCodeSplitting: true, routeFileIgnorePattern: "\\.test\\." }),
    react(),
    // The app is installable and opens without a network: a manifest, and a service worker that keeps the built app.
    // The service worker is our own file (`src/sw.ts`: it also shows the notifications), so the plugin only injects the
    // list of the files of the build into it (`injectManifest`). `prompt`: a new version installs in the background and
    // waits, the app decides when to reload (`src/pwa/update.ts`). `injectRegister: false`: `src/main.tsx` registers it.
    // https://vite-pwa-org.netlify.app/guide/inject-manifest.html
    // https://vite-pwa-org.netlify.app/guide/prompt-for-update.html
    // https://vite-pwa-org.netlify.app/guide/register-service-worker.html
    VitePWA({
      strategies: "injectManifest",
      srcDir: "src",
      filename: "sw.ts",
      registerType: "prompt",
      injectRegister: false,
      // The files that the service worker keeps: the pages, scripts, styles and images of the build, and the manifest.
      // https://vite-pwa-org.netlify.app/workbox/inject-manifest.html
      // The setup page (`wifi.html` and its own chunks) is only served on the setup Wi-Fi: the app does not keep it.
      // `globIgnores` replaces the default of the plugin, repeated first.
      injectManifest: {
        globPatterns: ["**/*.{js,css,html,png,svg,webmanifest}"],
        globIgnores: ["**/node_modules/**/*", "wifi.html", "assets/wifi-*"],
      },
      // The patterns above already take the icons of the manifest: without this, the plugin lists them a second time.
      includeManifestIcons: false,
      // No service worker with `npm run dev`: a cache would hide the changes. To try it: `npm run build`, then
      // `npm run preview` (port 4173, which relays `/api` to `just web`).
      // https://vite-pwa-org.netlify.app/guide/development.html
      devOptions: { enabled: false },
      // https://vite-pwa-org.netlify.app/guide/pwa-minimal-requirements.html
      // https://developer.mozilla.org/en-US/docs/Web/Manifest
      manifest: {
        name: "Marmotte",
        short_name: "Marmotte",
        lang: "fr",
        start_url: "/",
        scope: "/",
        display: "standalone",
        background_color: BACKGROUND_COLOR,
        theme_color: BACKGROUND_COLOR,
        icons: [
          { src: "icons/icon-192.png", sizes: "192x192", type: "image/png" },
          { src: "icons/icon-512.png", sizes: "512x512", type: "image/png" },
          { src: "icons/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
        ],
      },
    }),
    // VitePWA links the manifest in every page: the setup page is served `/assets/` only, and is not installed.
    // https://vite.dev/guide/api-plugin#transformindexhtml
    {
      name: "marmotte:no-manifest-on-the-setup-page",
      enforce: "post",
      transformIndexHtml: {
        order: "post",
        handler: (html, { filename }) =>
          filename.endsWith("wifi.html") ? html.replace(/<link rel="manifest"[^>]*>/, "") : html,
      },
    },
  ],
  build: {
    // Two pages: the app, and the setup page of the Wi-Fi of the babyphone.
    // https://vite.dev/guide/build#multi-page-app
    rolldownOptions: { input: { main: "index.html", wifi: "wifi.html" } },
  },
  server: {
    // The web service (`just web`) serves the API on port 8000: the dev server asks it, so the app calls `/api/...`
    // on its own origin, as in production.
    proxy: {
      // The setup page, tried on the PC: nginx sets this header on the setup Wi-Fi of the Pi, and the browser would
      // send this origin there. Before `/api`: the first entry that matches wins.
      // https://vite.dev/config/server-options#server-proxy
      "/api/setup-wifi": {
        target: "http://localhost:8000",
        headers: { "x-marmotte-setup": "1", origin: "http://10.42.0.1" },
      },
      "/api": "http://localhost:8000",
    },
  },
  preview: {
    // `npm run preview` takes the proxy of `server` (`preview.proxy` defaults to `server.proxy`): by hand, it sends `/api` to
    // the web service too. The Playwright journeys (`MARMOTTE_E2E=1`, set by `playwright.config.ts`) fake the babyphone in
    // the page, but WebKit sends a request that is still in flight when a test ends to the server: it must never find a real
    // back-end behind it, so the proxy is off for them (`undefined` leaves the default).
    // https://vite.dev/config/preview-options#preview-proxy
    proxy: process.env.MARMOTTE_E2E === "1" ? {} : undefined,
    // https://vite.dev/config/preview-options#preview-headers
    headers: { "Content-Security-Policy": CONTENT_SECURITY_POLICY },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./vitest.setup.ts"],
    // The journeys of `e2e/` are Playwright's (`npm run e2e`): Vitest would take their `*.spec.ts` for its own tests.
    exclude: [...configDefaults.exclude, "e2e/**"],
  },
});
