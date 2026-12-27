/** The bars of a signal of `signal` percent, at the thresholds of `nmcli`. */
export function signalBars(signal: number): 0 | 1 | 2 | 3 | 4 {
  if (signal > 80) return 4;
  if (signal > 55) return 3;
  if (signal > 30) return 2;
  if (signal > 5) return 1;
  return 0;
}
