/// <reference types="vitest/config" />
import { tanstackRouter } from "@tanstack/router-plugin/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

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
  ],
  server: {
    // The web service (`just web`) serves the API on port 8000: the dev server asks it, so the app calls `/api/...`
    // on its own origin, as in production.
    proxy: { "/api": "http://localhost:8000" },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./vitest.setup.ts"],
  },
});
