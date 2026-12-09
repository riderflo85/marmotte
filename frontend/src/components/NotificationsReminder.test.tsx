import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { setPhoneId } from "../device/identity.ts";
import type { PushEnv } from "../device/notifications.ts";
import { makeFakePush } from "../test/fakePush.ts";
import { NotificationsReminder } from "./NotificationsReminder.tsx";

/** Renders the reminder in a router that has the `/settings` path, as the link needs one. */
async function renderReminder(env: PushEnv) {
  const root = createRootRoute({ component: () => <NotificationsReminder env={env} /> });
  const settings = createRoute({ getParentRoute: () => root, path: "/settings", component: () => <h1>Réglages</h1> });
  const router = createRouter({
    routeTree: root.addChildren([settings]),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  });
  await router.load();
  render(<RouterProvider router={router} />);
}

describe("NotificationsReminder", () => {
  it("is a discreet link to the settings while the device has no id", async () => {
    // GIVEN a device whose permission is granted, but that the babyphone never registered
    const { env } = makeFakePush({ permission: "granted" });

    // WHEN the reminder shows
    await renderReminder(env);

    // THEN it is a link to the settings
    expect(await screen.findByRole("link")).toHaveAttribute("href", "/settings");
    expect(screen.getByText(/ne sont pas activées sur cet appareil/)).toBeInTheDocument();
  });

  it.each([["default"], ["denied"]] as const)("is shown when the permission is %s", async (permission) => {
    // GIVEN a device that has an id, and a permission that is not granted
    const { env } = makeFakePush({ permission });
    setPhoneId(localStorage, 3);

    // WHEN the reminder shows
    await renderReminder(env);

    // THEN it is there
    expect(await screen.findByRole("link")).toHaveAttribute("href", "/settings");
  });

  it("is shown in a browser that has no notifications at all", async () => {
    // GIVEN a browser without Notification
    const { env } = makeFakePush({ supported: false });

    // WHEN the reminder shows
    await renderReminder(env);

    // THEN it is there: the settings explain what to do
    expect(await screen.findByRole("link")).toHaveAttribute("href", "/settings");
  });

  it("is not shown when the permission is granted and the device has an id", async () => {
    // GIVEN a device whose notifications are on
    const { env } = makeFakePush({ permission: "granted" });
    setPhoneId(localStorage, 3);

    // WHEN the reminder shows
    await renderReminder(env);

    // THEN there is nothing to remind
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.queryByText(/pas activées/)).not.toBeInTheDocument();
  });
});
