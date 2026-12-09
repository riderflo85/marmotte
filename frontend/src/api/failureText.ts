import { ApiRefusal, isUnreachable } from "./client.ts";
import { refusalText } from "./refusals.ts";

/** What the parent reads when the babyphone gave no answer at all (network failure, timeout). */
const UNREACHABLE_TEXT = "Le babyphone ne répond pas.";

/**
 * What the parent reads when a request to the babyphone failed (provisional texts: lot 12): the text of the code when the
 * babyphone refused, `unreachable` ("Le babyphone ne répond pas." unless the caller words it otherwise) when no answer
 * came (network, timeout), and `fallback` for any other failure (a failed generated call is not always an `ErrorOut`).
 */
export function failureText(error: unknown, fallback: string, unreachable: string = UNREACHABLE_TEXT): string {
  if (error instanceof ApiRefusal) {
    return refusalText(error.code);
  }
  if (isUnreachable(error)) {
    return unreachable;
  }
  return fallback;
}
