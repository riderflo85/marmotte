import { createFileRoute } from "@tanstack/react-router";

import { SettingsScreen } from "../components/SettingsScreen.tsx";

// https://tanstack.com/router/latest/docs/framework/react/routing/file-based-routing
export const Route = createFileRoute("/settings")({ component: SettingsScreen });
