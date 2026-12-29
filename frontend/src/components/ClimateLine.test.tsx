import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { ClimateOut } from "../api/generated";
import { makeState } from "../test/stateFixture.ts";
import { ClimateLine } from "./ClimateLine.tsx";

const RECEIVED_AT = new Date(2026, 11, 29, 14, 32).getTime();

/** The climate of a state: 19,4 °C and 48 %, both green, measured just now, unless `overrides` says not. */
function climate(overrides: Partial<ClimateOut> = {}): ClimateOut {
  return { ...makeState().climate, ...overrides };
}

const NO_SENSOR = climate({
  temperature_c: null,
  temperature_level: null,
  humidity: null,
  humidity_level: null,
  age_s: null,
});

/** The values of the line as they are read: the mark, the figure and the word of each. */
function values(container: HTMLElement): (string | null)[] {
  return [...container.querySelectorAll("[data-level]")].map((value) => value.textContent);
}

describe("ClimateLine", () => {
  it.each([
    ["green", "●", "idéal"],
    ["yellow", "▲", "acceptable"],
    ["orange", "⚠\uFE0E", "à corriger"],
  ] as const)("doubles the colour %s with a mark and a hidden word", (level, mark, word) => {
    // GIVEN a climate of that colour
    const { container } = render(
      <ClimateLine climate={climate({ temperature_level: level, humidity_level: level })} receivedAt={RECEIVED_AT} />,
    );

    // THEN each value has its mark, kept from the screen readers, and its word for them
    expect(values(container)).toEqual([`${mark} 19,4\u00a0°C, ${word}`, `${mark} 48\u00a0%, ${word}`]);
    const hidden = [...container.querySelectorAll('[aria-hidden="true"]')].map((element) => element.textContent);
    expect(hidden).toEqual([`${mark} `, `${mark} `]);
    expect([...container.querySelectorAll("[data-level]")].map((value) => value.getAttribute("data-level"))).toEqual([
      level,
      level,
    ]);
  });

  it("colours each value by itself", () => {
    // GIVEN a yellow temperature and an orange humidity
    const { container } = render(
      <ClimateLine
        climate={climate({ temperature_level: "yellow", humidity_level: "orange" })}
        receivedAt={RECEIVED_AT}
      />,
    );

    // THEN
    expect(values(container)[0]).toContain("acceptable");
    expect(values(container)[1]).toContain("à corriger");
  });

  it("says when it was measured, from the age of the measure", () => {
    // GIVEN a measure that was 40 s old when the message came, at 14:32
    const { container } = render(<ClimateLine climate={climate({ age_s: 40 })} receivedAt={RECEIVED_AT} />);

    // THEN
    expect(container).toHaveTextContent("mesuré à 14:31");
  });

  it("says that the sensor is unavailable", () => {
    // GIVEN no recent measure
    const { container } = render(<ClimateLine climate={NO_SENSOR} receivedAt={RECEIVED_AT} />);

    // THEN
    expect(container).toHaveTextContent(/^Capteur indisponible$/);
  });

  it("shows the values alone on the live, without the time", () => {
    // GIVEN / WHEN
    const { container } = render(<ClimateLine climate={climate()} receivedAt={RECEIVED_AT} compact />);

    // THEN
    expect(values(container)).toHaveLength(2);
    expect(container).not.toHaveTextContent("mesuré");
  });

  it("shows nothing on the live without a sensor", () => {
    // GIVEN / WHEN
    const { container } = render(<ClimateLine climate={NO_SENSOR} receivedAt={RECEIVED_AT} compact />);

    // THEN
    expect(container).toBeEmptyDOMElement();
  });
});
