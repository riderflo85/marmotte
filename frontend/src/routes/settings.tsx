import { createFileRoute } from "@tanstack/react-router";

// https://tanstack.com/router/latest/docs/framework/react/routing/file-based-routing
export const Route = createFileRoute("/settings")({ component: () => <h1>Réglages</h1> });
