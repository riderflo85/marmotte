import { createFileRoute } from "@tanstack/react-router";

import { PhonesScreen } from "../components/PhonesScreen.tsx";

// https://tanstack.com/router/latest/docs/framework/react/routing/file-based-routing
export const Route = createFileRoute("/phones")({ component: PhonesScreen });
