import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, onTestFinished, vi } from "vitest";

import { stubMatchMedia } from "../test/fakeMatchMedia.ts";
import { useMediaQuery, WIDE_QUERY } from "./useMediaQuery.ts";

describe("useMediaQuery", () => {
  it("says whether the query matches", () => {
    // GIVEN a screen that matches one query and not the other
    stubMatchMedia({ "(min-width: 10px)": true });

    // WHEN a component asks about each
    const matching = renderHook(() => useMediaQuery("(min-width: 10px)"));
    const other = renderHook(() => useMediaQuery("(min-width: 20px)"));

    // THEN it hears the truth
    expect(matching.result.current).toBe(true);
    expect(other.result.current).toBe(false);
  });

  it("follows the screen when it changes", () => {
    // GIVEN a narrow screen
    const screen = stubMatchMedia({ [WIDE_QUERY]: false });
    const { result } = renderHook(() => useMediaQuery(WIDE_QUERY));
    expect(result.current).toBe(false);

    // WHEN it gets wide (a tablet turned, a window enlarged)
    act(() => {
      screen.set(WIDE_QUERY, true);
    });

    // THEN the hook says so, and says the opposite when it gets narrow again
    expect(result.current).toBe(true);
    act(() => {
      screen.set(WIDE_QUERY, false);
    });
    expect(result.current).toBe(false);
  });

  it("is false where the browser has no matchMedia", () => {
    // GIVEN a browser without `matchMedia`
    vi.stubGlobal("matchMedia", undefined);
    onTestFinished(() => {
      vi.unstubAllGlobals();
    });

    // WHEN a component asks
    const { result } = renderHook(() => useMediaQuery(WIDE_QUERY));

    // THEN the screen counts as narrow
    expect(result.current).toBe(false);
  });

  it("stops listening when the component goes away", () => {
    // GIVEN a component that listens to a query
    const screen = stubMatchMedia({ [WIDE_QUERY]: false });
    const { unmount } = renderHook(() => useMediaQuery(WIDE_QUERY));
    expect(screen.listenerCount(WIDE_QUERY)).toBe(1);

    // WHEN it goes away
    unmount();

    // THEN it took its listener off
    expect(screen.listenerCount(WIDE_QUERY)).toBe(0);
  });
});
