import { createFileRoute } from "@tanstack/react-router";

import { validateSetupSearch } from "../state/setupStep.ts";

// `validateSearch` types the `?step=` parameter of the address and gives it a value when it is missing or wrong.
// https://tanstack.com/router/latest/docs/framework/react/guide/search-params#validating-search-params
export const Route = createFileRoute("/setup")({
  validateSearch: validateSetupSearch,
  component: () => <h1>Mise en place</h1>,
});
