import { createFileRoute } from "@tanstack/react-router";

import { UnpairedScreen } from "../components/UnpairedScreen.tsx";

// https://tanstack.com/router/latest/docs/framework/react/routing/file-based-routing
export const Route = createFileRoute("/unpaired")({ component: UnpairedScreen });
