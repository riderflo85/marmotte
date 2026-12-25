import { useRef, useState } from "react";

import type { ApiRefusal } from "../../api/client.ts";
import { refusalText } from "../../api/refusals.ts";
import { type Sent, sendAndCheck } from "../../state/enterNest.ts";
import { useCountdown } from "../useCountdown.ts";

type Request<T> = {
  send: () => Promise<T>;
  /** Reads the babyphone again after a silence: resolves only if the change was made. */
  check: () => Promise<unknown>;
  /** What the parent reads when nothing says that it was made. */
  unconfirmed: string;
  /** The sentence of a refusal, when the one of its code is not enough. */
  refused?: (refusal: ApiRefusal) => string | null;
};

/**
 * One change of the nest at a time (a second tap sends nothing), its failure in words, and the wait after too many wrong
 * codes. Not a TanStack mutation: the check after a silence is part of it.
 */
export function useSending() {
  const sending = useRef(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [tooMany, setTooMany] = useState(false);
  const [wait, startWait] = useCountdown();
  const waiting = tooMany && wait > 0;

  /** Sends, and gives what came of it, or `null` if it was not sent. */
  const run = async <T>({ send, check, unconfirmed, refused }: Request<T>): Promise<Sent<T> | null> => {
    if (sending.current || waiting) {
      return null;
    }
    sending.current = true;
    setBusy(true);
    setProblem(null);
    setTooMany(false);
    const sent = await sendAndCheck(send, check);
    sending.current = false;
    setBusy(false);
    if (sent.kind === "refused" && sent.refusal.code === "too_many_attempts" && sent.refusal.retryAfterS !== null) {
      setTooMany(true);
      startWait(sent.refusal.retryAfterS);
    } else if (sent.kind === "refused") {
      setProblem(refused?.(sent.refusal) ?? refusalText(sent.refusal.code));
    } else if (sent.kind === "unconfirmed") {
      setProblem(unconfirmed);
    } else if (sent.kind === "failed") {
      setProblem(refusalText(""));
    }
    return sent;
  };

  return { busy, problem, setProblem, waiting, wait, run };
}
