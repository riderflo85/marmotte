import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { SoundState } from "../live/sound.ts";
import { SoundButton } from "./SoundButton.tsx";

describe("SoundButton", () => {
  it.each([
    ["on", "Son : activé"],
    ["muted", "Son : coupé pour ce live"],
    ["kept-muted", "Son : coupé et gardé"],
  ] as const)("says the state of the sound: %s", (state, name) => {
    // GIVEN / WHEN a button in the given state
    render(<SoundButton state={state} onPress={() => {}} />);

    // THEN its name says the state
    expect(screen.getByRole("button", { name })).toBeInTheDocument();
  });

  it.each<[SoundState]>([["on"], ["muted"], ["kept-muted"]])("tells when it is pressed: %s", (state) => {
    // GIVEN a button
    const onPress = vi.fn();
    render(<SoundButton state={state} onPress={onPress} />);

    // WHEN it is pressed
    fireEvent.click(screen.getByRole("button"));

    // THEN the screen is told once
    expect(onPress).toHaveBeenCalledTimes(1);
  });
});
