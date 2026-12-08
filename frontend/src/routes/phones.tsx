import { createFileRoute } from "@tanstack/react-router";

// https://tanstack.com/router/latest/docs/framework/react/routing/file-based-routing
export const Route = createFileRoute("/phones")({ component: () => <h1>Téléphones</h1> });
