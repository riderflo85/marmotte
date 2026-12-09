/**
 * The storage of the device (`localStorage`: what the device keeps between two launches of the app), or `null` where
 * the browser refuses it: with the cookies blocked, merely reading `localStorage` throws. What needs the storage
 * (the sound kept muted, the identity of the device) must go on without it.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Window/localStorage
 * https://developer.mozilla.org/en-US/docs/Web/API/Web_Storage_API/Using_the_Web_Storage_API
 */
export function deviceStorage(): Storage | null {
  try {
    return window.localStorage;
  } catch (error) {
    console.warn("The storage of the device is not available.", error);
    return null;
  }
}
