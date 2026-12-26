import js from "@eslint/js";
import globals from "globals";
import reactHooks from "eslint-plugin-react-hooks";
import reactRefresh from "eslint-plugin-react-refresh";
import tseslint from "typescript-eslint";
import { defineConfig, globalIgnores } from "eslint/config";

export default defineConfig([
  // Generated code (`npm run api:generate`, the TanStack Router plugin) is never edited by hand: its generator's
  // format is the reference.
  globalIgnores([
    "dist",
    "src/api/generated",
    "src/routeTree.gen.ts",
    "test-results",
    "playwright-report",
    "blob-report",
  ]),
  // The scripts run by Node (`just setup-wifi`) and their tests.
  {
    files: ["scripts/*.mjs"],
    extends: [js.configs.recommended],
    languageOptions: { globals: globals.node },
  },
  {
    files: ["**/*.{ts,tsx}"],
    extends: [
      js.configs.recommended,
      tseslint.configs.recommended,
      reactHooks.configs.flat.recommended,
      reactRefresh.configs.vite,
    ],
  },
  // The pages and the tests run in a browser; the service worker runs in a worker, which has no `window` or `document`:
  // ESLint must flag their use there, and know `self`, `clients` and `registration`.
  {
    files: ["**/*.{ts,tsx}"],
    ignores: ["src/sw.ts"],
    languageOptions: { globals: globals.browser },
  },
  {
    files: ["src/sw.ts"],
    languageOptions: { globals: globals.serviceworker },
  },
]);
