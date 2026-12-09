import { createFileRoute } from "@tanstack/react-router";

import { WelcomeScreen } from "../components/WelcomeScreen.tsx";

// https://tanstack.com/router/latest/docs/framework/react/routing/file-based-routing
export const Route = createFileRoute("/welcome")({ component: WelcomeScreen });
