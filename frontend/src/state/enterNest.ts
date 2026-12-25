/*
 * One try to get into the nest (create it, join it, come back as super admin), and what the app can say of it (no React).
 */
import { ApiRefusal, fetchWithTimeout, isUnreachable, PAIRING_TIMEOUT_MS } from "../api/client.ts";
import type { PairedOut } from "../api/generated";

/**
 * What a try came to:
 * - `paired`: the device is in. `paired` is `null` when the answer never came and the state said it afterwards;
 * - `refused`: the babyphone said no;
 * - `unconfirmed`: no answer, and the state does not say the device is paired: it may have worked all the same;
 * - `failed`: an answer the app does not know.
 */
export type Entry =
  | { kind: "paired"; paired: PairedOut | null }
  | { kind: "refused"; refusal: ApiRefusal }
  | { kind: "unconfirmed" }
  | { kind: "failed" };

/** What a request that changes the nest came to, told as `Entry` is; `data` is `null` when only `check` said it. */
export type Sent<T> =
  | { kind: "done"; data: T | null }
  | { kind: "refused"; refusal: ApiRefusal }
  | { kind: "unconfirmed" }
  | { kind: "failed" };

/**
 * Sends a change with `send`. When no answer comes, it may have been done all the same: `check` reads the babyphone
 * again, and resolves only if it was. Nothing is logged: the codes are in there.
 */
export async function sendAndCheck<T>(send: () => Promise<T>, check: () => Promise<unknown>): Promise<Sent<T>> {
  try {
    return { kind: "done", data: await send() };
  } catch (error) {
    if (error instanceof ApiRefusal) {
      return { kind: "refused", refusal: error };
    }
    if (!isUnreachable(error)) {
      return { kind: "failed" };
    }
    try {
      await check();
      return { kind: "done", data: null };
    } catch {
      return { kind: "unconfirmed" };
    }
  }
}

/**
 * Sends one way into the nest with `send`. When no answer comes, the pairing is checked with `check` (a request that
 * only a paired device gets an answer to) before anybody proposes a new try.
 */
export async function enterNest(send: () => Promise<PairedOut>, check: () => Promise<unknown>): Promise<Entry> {
  const sent = await sendAndCheck(send, check);
  return sent.kind === "done" ? { kind: "paired", paired: sent.data } : sent;
}

/**
 * What a request of a way into the nest adds to the generated function: a delay of its own.
 *
 * https://heyapi.dev/openapi-ts/clients/fetch
 */
export function pairingRequest(): { throwOnError: true; fetch: typeof fetch } {
  return { throwOnError: true, fetch: fetchWithTimeout(PAIRING_TIMEOUT_MS) };
}

/** The shortest security code the babyphone takes. */
const SECURITY_CODE_MIN_LENGTH = 8;

/** Whether a security code is long enough, counted in characters as the babyphone counts them. */
export function isLongEnough(securityCode: string): boolean {
  return Array.from(securityCode).length >= SECURITY_CODE_MIN_LENGTH;
}
