import { createFileRoute } from "@tanstack/react-router";

// https://tanstack.com/router/latest/docs/framework/react/routing/file-based-routing
export const Route = createFileRoute("/welcome")({ component: () => <h1>Bienvenue</h1> });
