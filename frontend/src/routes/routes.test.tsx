import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { renderApp } from "../test/renderApp.tsx";

/** Each path of the app, with the provisional title of its screen. */
const SCREENS = [
  ["/", "État"],
  ["/live", "Live"],
  ["/setup", "Mise en place"],
  ["/phones", "Téléphones"],
  ["/settings", "Réglages"],
  ["/welcome", "Bienvenue"],
] as const;

describe("the routes", () => {
  it.each(SCREENS)("each path shows its screen: %s", async (path, title) => {
    // GIVEN the app
    // WHEN it opens on a path
    await renderApp(path);

    // THEN the screen of that path shows its title, and only that one
    expect(await screen.findByRole("heading", { level: 1, name: title })).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  });

  it.each([
    ["no step", "/setup"],
    ["a value that is not a step", "/setup?step=x"],
  ])("setup step defaults to framing and ignores an unknown value: %s", async (_case, path) => {
    // GIVEN / WHEN the setup screen opens on an address with no step, or a wrong one
    const { router } = await renderApp(path);
    await screen.findByRole("heading", { name: "Mise en place" });

    // THEN the step is the framing
    expect(router.state.matches.at(-1)?.search).toEqual({ step: "framing" });
  });

  it("setup step keeps a known value", async () => {
    // GIVEN / WHEN the setup screen opens on the microphone step
    const { router } = await renderApp("/setup?step=mic");
    await screen.findByRole("heading", { name: "Mise en place" });

    // THEN the step is the microphone
    expect(router.state.matches.at(-1)?.search).toEqual({ step: "mic" });
  });
});

describe("the nav bar", () => {
  it("the nav bar links to the four main screens", async () => {
    // GIVEN / WHEN the app is open
    await renderApp("/");

    // THEN the nav bar links to the four main screens, in order
    const nav = await screen.findByRole("navigation");
    const links = within(nav).getAllByRole("link");
    expect(links.map((link) => [link.textContent, link.getAttribute("href")])).toEqual([
      ["État", "/"],
      ["Live", "/live"],
      ["Téléphones", "/phones"],
      ["Réglages", "/settings"],
    ]);
  });

  it("the nav bar marks the current screen only", async () => {
    // GIVEN / WHEN the app is open on the live
    await renderApp("/live");

    // THEN only the link of the live is the current page (the state link is not, though "/" starts every path)
    const nav = await screen.findByRole("navigation");
    expect(within(nav).getByRole("link", { name: "Live" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "État" })).not.toHaveAttribute("aria-current");
  });
});
