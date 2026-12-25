import { useCallback, useEffect, useState } from "react";

/**
 * A wait that counts down: the seconds left (0 when there is none) and the way to start one. It counts to the instant it
 * ends, so a page that slept does not wait longer; and never for longer than asked, so a clock that goes back does not
 * either.
 */
export function useCountdown(): [left: number, start: (seconds: number) => void] {
  const [wait, setWait] = useState({ end: 0, now: 0 });
  const [delay, setDelay] = useState(0);
  const left = Math.max(0, Math.ceil((wait.end - wait.now) / 1000));
  const running = left > 0;

  // https://developer.mozilla.org/en-US/docs/Web/API/Window/setInterval
  useEffect(() => {
    if (!running) {
      return;
    }
    const timer = setInterval(() => {
      const now = Date.now();
      setWait(({ end }) => ({ end: Math.min(end, now + delay * 1000), now }));
    }, 1000);
    return () => clearInterval(timer);
  }, [running, delay]);

  const start = useCallback((seconds: number) => {
    const now = Date.now();
    setDelay(seconds);
    setWait({ end: now + seconds * 1000, now });
  }, []);

  return [left, start];
}
