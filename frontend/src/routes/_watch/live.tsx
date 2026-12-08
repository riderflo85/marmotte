import { createFileRoute } from "@tanstack/react-router";

// https://tanstack.com/router/latest/docs/framework/react/routing/file-based-routing
export const Route = createFileRoute("/_watch/live")({ component: () => <h1>Live</h1> });
