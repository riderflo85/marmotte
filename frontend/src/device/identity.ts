/*
 * What the device keeps of itself between two launches of the app: the identifier the babyphone gave it, its name, and
 * whether the first launch is over. The `Storage` is given by the caller (`deviceStorage()`, or one of a test): the
 * browser may refuse it, and what is kept here is a convenience, so no read or write ever throws.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Web_Storage_API/Using_the_Web_Storage_API
 */

/** The key of the identifier that the babyphone gave to this device (`phone_id` of its answer to a subscription). */
export const PHONE_ID_KEY = "marmotte.phoneId";

/** The key of the name of this device, as the parents see it in the list of the phones of the babyphone. */
export const DEVICE_NAME_KEY = "marmotte.deviceName";

/** The key of the marker "the first launch is over". */
export const WELCOME_DONE_KEY = "marmotte.welcomeDone";

/** The value kept under `WELCOME_DONE_KEY` when the first launch is over. */
const DONE = "true";

/** The text kept under `key`, or `null` when there is none or the storage refuses to be read. */
function read(storage: Storage, key: string): string | null {
  try {
    return storage.getItem(key);
  } catch (error) {
    console.warn(`The storage of the device cannot be read (${key}).`, error);
    return null;
  }
}

/** Keeps `value` under `key`; a storage that refuses (full, private mode) only leaves the device as it was. */
function write(storage: Storage, key: string, value: string): void {
  try {
    storage.setItem(key, value);
  } catch (error) {
    console.warn(`The storage of the device cannot be written (${key}).`, error);
  }
}

/** The identifier of this device at the babyphone, or `null` if it never registered (or the value is not an id). */
export function getPhoneId(storage: Storage): number | null {
  const raw = read(storage, PHONE_ID_KEY);
  // An identifier is a whole number from 1: nothing else was ever stored by `setPhoneId`.
  return raw !== null && /^[1-9]\d*$/.test(raw) ? Number(raw) : null;
}

/** Keeps the identifier that the babyphone gave to this device. */
export function setPhoneId(storage: Storage, id: number): void {
  write(storage, PHONE_ID_KEY, String(id));
}

/** The name of this device, or `null` if the parent never chose one. */
export function getDeviceName(storage: Storage): string | null {
  return read(storage, DEVICE_NAME_KEY);
}

/** Keeps the name of this device. */
export function setDeviceName(storage: Storage, name: string): void {
  write(storage, DEVICE_NAME_KEY, name);
}

/** The longest name of a device, in characters: the one of `Phone.name` in the babyphone, which refuses a longer name. */
export const MAX_DEVICE_NAME_LENGTH = 40;

/**
 * What a field of the name keeps of what the parent typed or pasted: the first `MAX_DEVICE_NAME_LENGTH` characters
 * (`maxLength` of the field limits what is typed, this what is pasted).
 *
 * https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/maxlength
 */
export function limitDeviceName(typed: string): string {
  return typed.slice(0, MAX_DEVICE_NAME_LENGTH);
}

/** The name to keep of what the parent typed: without the spaces around it. Nothing left (`""`) is no name. */
export function cleanDeviceName(typed: string): string {
  return typed.trim();
}

/** Whether the first launch is over (installation, name, notifications: done, or put off with "Plus tard"). */
export function isWelcomeDone(storage: Storage): boolean {
  return read(storage, WELCOME_DONE_KEY) === DONE;
}

/** Remembers that the first launch is over. */
export function setWelcomeDone(storage: Storage): void {
  write(storage, WELCOME_DONE_KEY, DONE);
}
