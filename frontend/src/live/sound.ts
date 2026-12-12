/**
 * The key under which the device keeps that the sound of the live stays muted (`"1"`): the next live starts muted, with
 * the button showing it.
 */
export const SOUND_KEPT_MUTED_KEY = "marmotte.soundKeptMuted";

/**
 * What the button of the sound says, one button with three states:
 * - `on`: the sound plays (the live tries to start with it);
 * - `muted`: muted for this live only, the next one tries the sound again;
 * - `kept-muted`: muted, and the device keeps it: the next live starts muted.
 */
export type SoundState = "on" | "muted" | "kept-muted";

/** The state a press of the button leads to: `on`, then `muted`, then `kept-muted`, then `on` again. */
export function nextSoundState(state: SoundState): SoundState {
  switch (state) {
    case "on":
      return "muted";
    case "muted":
      return "kept-muted";
    case "kept-muted":
      return "on";
  }
}

/**
 * The state the live starts in: `kept-muted` when the device kept it so, `on` otherwise. A storage the browser refuses
 * to read (blocked by the settings of the browser) counts as empty: the live opens all the same.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Storage/getItem
 */
export function loadSoundState(storage: Storage): SoundState {
  try {
    return storage.getItem(SOUND_KEPT_MUTED_KEY) === "1" ? "kept-muted" : "on";
  } catch (error) {
    console.warn("The sound setting could not be read.", error);
    return "on";
  }
}

/**
 * Keeps the state on the device: only `kept-muted` is kept, and any other state erases the mark. A storage that
 * refuses (private mode, full) is not an error for the live: the button works for this live all the same.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Storage/setItem
 * https://developer.mozilla.org/en-US/docs/Web/API/Storage/removeItem
 */
export function saveSoundState(storage: Storage, state: SoundState): void {
  try {
    if (state === "kept-muted") {
      storage.setItem(SOUND_KEPT_MUTED_KEY, "1");
    } else {
      storage.removeItem(SOUND_KEPT_MUTED_KEY);
    }
  } catch (error) {
    console.warn("The sound setting could not be kept.", error);
  }
}
