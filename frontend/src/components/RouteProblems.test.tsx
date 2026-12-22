import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { stubMatchMedia } from "../test/fakeMatchMedia.ts";
import { renderApp } from "../test/renderApp.tsx";
import { ErrorScreen } from "./RouteProblems.tsx";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("the screen of an address that does not exist", () => {
  it("says so in French and leads back to the state", async () => {
    // GIVEN the app opened on a phone, on an address it has no screen for
    stubMatchMedia();
    const { router } = await renderApp("/nope");

    // THEN the parent reads that the page does not exist, not the English text of the router, with the shell around it
    expect(await screen.findByText("Cette page n'existe pas.")).toBeInTheDocument();
    expect(screen.queryByText(/Not Found/i)).not.toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Navigation principale" })).toBeInTheDocument();

    // WHEN the parent follows the link to the state
    fireEvent.click(screen.getByRole("link", { name: "Voir l'état" }));

    // THEN the app is on the state
    expect(await screen.findByRole("heading", { level: 1, name: "État" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
  });
});

describe("the screen of an error", () => {
  it("says that something went wrong, in French, and offers to reload", () => {
    // GIVEN a screen that failed to render or to load
    const reload = vi.fn<() => void>();
    vi.stubGlobal("location", { ...window.location, reload });
    render(<ErrorScreen />);

    // THEN the parent reads a sentence of their own language
    expect(screen.getByText("Un problème est survenu.")).toBeInTheDocument();
    expect(reload).not.toHaveBeenCalled();

    // WHEN the parent presses "Recharger"
    fireEvent.click(screen.getByRole("button", { name: "Recharger" }));

    // THEN the page loads again
    expect(reload).toHaveBeenCalledTimes(1);
  });
});
