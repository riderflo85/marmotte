import { afterEach, describe, expect, it, vi } from "vitest";

import { loadSoundState, nextSoundState, saveSoundState, SOUND_KEPT_MUTED_KEY, type SoundState } from "./sound.ts";

/** A `Storage` in memory: the tests do not touch the one of the browser. */
function memoryStorage(initial: Record<string, string> = {}): Storage {
  const items = new Map(Object.entries(initial));
  return {
    get length() {
      return items.size;
    },
    clear: () => items.clear(),
    getItem: (key) => items.get(key) ?? null,
    key: (index) => [...items.keys()][index] ?? null,
    removeItem: (key) => {
      items.delete(key);
    },
    setItem: (key, value) => {
      items.set(key, value);
    },
  };
}

describe("nextSoundState", () => {
  it("cycles on, muted, kept muted, on", () => {
    // GIVEN the sound is on
    let state: SoundState = "on";

    // WHEN the button is pressed four times
    const seen: SoundState[] = [];
    for (let press = 0; press < 4; press += 1) {
      state = nextSoundState(state);
      seen.push(state);
    }

    // THEN the sound goes muted for this live, muted and kept, then on again
    expect(seen).toEqual(["muted", "kept-muted", "on", "muted"]);
  });
});

describe("saveSoundState", () => {
  it("only kept muted is stored", () => {
    // GIVEN a device that kept the sound muted
    const storage = memoryStorage();

    // WHEN each state is saved in turn
    saveSoundState(storage, "kept-muted");
    const afterKeptMuted = storage.getItem(SOUND_KEPT_MUTED_KEY);
    saveSoundState(storage, "muted");
    const afterMuted = storage.getItem(SOUND_KEPT_MUTED_KEY);
    saveSoundState(storage, "kept-muted");
    saveSoundState(storage, "on");
    const afterOn = storage.getItem(SOUND_KEPT_MUTED_KEY);

    // THEN kept muted is the only one that leaves a mark, and any other state erases it
    expect(afterKeptMuted).toBe("1");
    expect(afterMuted).toBeNull();
    expect(afterOn).toBeNull();
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("loadSoundState", () => {
  it("starts kept muted when stored", () => {
    // GIVEN a device that kept the sound muted
    const storage = memoryStorage({ [SOUND_KEPT_MUTED_KEY]: "1" });

    // WHEN the live starts
    // THEN the sound starts kept muted
    expect(loadSoundState(storage)).toBe("kept-muted");
  });

  it.each([
    ["nothing stored", {}],
    ["another value", { [SOUND_KEPT_MUTED_KEY]: "0" }],
  ])("starts with the sound on when %s", (_case, items) => {
    // GIVEN a device that kept nothing
    const storage = memoryStorage(items);

    // WHEN the live starts
    // THEN the sound starts on
    expect(loadSoundState(storage)).toBe("on");
  });

  it("starts with the sound on when the storage cannot be read", () => {
    // GIVEN a storage that refuses to be read (a browser that blocks it)
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const storage = memoryStorage();
    storage.getItem = () => {
      throw new DOMException("Blocked", "SecurityError");
    };

    // WHEN the live starts
    // THEN the sound starts on (the live must open all the same), and the failure is logged, not thrown
    expect(loadSoundState(storage)).toBe("on");
    expect(warn).toHaveBeenCalledTimes(1);
  });

  it("does not throw when the storage cannot be written", () => {
    // GIVEN a storage that refuses to be written (private mode, full)
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const storage = memoryStorage();
    storage.setItem = () => {
      throw new DOMException("Full", "QuotaExceededError");
    };

    // WHEN the state is saved
    // THEN nothing is thrown (the button still works for this live), and the failure is logged
    expect(() => saveSoundState(storage, "kept-muted")).not.toThrow();
    expect(warn).toHaveBeenCalledTimes(1);
  });
});
