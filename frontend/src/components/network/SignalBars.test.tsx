import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { SignalBars } from "./SignalBars.tsx";

describe("SignalBars", () => {
  it.each([
    [90, "signal excellent"],
    [70, "signal bon"],
    [40, "signal moyen"],
    [10, "signal faible"],
    [0, "signal très faible"],
  ])("says %i %% in words", (signal, words) => {
    render(<SignalBars signal={signal} />);
    expect(screen.getByRole("img", { name: words })).toBeInTheDocument();
  });
});
