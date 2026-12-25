import { screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { useFakeApi } from "../test/fakeApi.ts";
import { renderApp } from "../test/renderApp.tsx";

beforeEach(() => {
  localStorage.clear();
});

describe("UnpairedScreen", () => {
  it("says how to come back, and leads to the pairing", async () => {
    // GIVEN a removed device (no route: the screen asks nothing of the babyphone but the state, refused)
    useFakeApi({ "GET /api/state": { status: 401, body: { detail: "x", code: "not_paired" } } });

    // WHEN it opens
    await renderApp("/unpaired");

    // THEN it says so, with the three ways back, a button to the pairing, and no nav bar
    expect(screen.getByRole("heading", { name: "Cet appareil n'est plus appairé" })).toBeInTheDocument();
    const ways = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(ways).toHaveLength(3);
    expect(screen.getByRole("link", { name: "Appairer cet appareil" })).toHaveAttribute("href", "/welcome");
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });
});
