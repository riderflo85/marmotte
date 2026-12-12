import { defineConfig } from "@hey-api/openapi-ts";

// https://heyapi.dev/openapi-ts/configuration
export default defineConfig({
  input: "openapi.json",
  output: "src/api/generated",
  plugins: [
    "@hey-api/client-fetch",
    // Enumerations become objects (`RefusalCode.NO_RECIPIENT`), so the app can loop over their values.
    { name: "@hey-api/typescript", enums: "javascript" },
    "@hey-api/sdk",
    "@tanstack/react-query",
  ],
});
