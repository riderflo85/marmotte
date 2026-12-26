import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { makeNearby } from "../../test/nearbyFixture.ts";
import { NetworkDetails } from "./NetworkDetails.tsx";

describe("NetworkDetails", () => {
  it("gives the signal in percent, the channel, the rate and the security", () => {
    const { container } = render(<NetworkDetails network={makeNearby({ signal: 70 })} />);
    expect(container).toHaveTextContent("Signal70 %Canal40Débit270 Mbit/sSécuritéWPA2");
  });

  it("says that an open network has no security", () => {
    render(<NetworkDetails network={makeNearby({ security: "" })} />);
    expect(screen.getByText("Aucune")).toBeInTheDocument();
  });
});
